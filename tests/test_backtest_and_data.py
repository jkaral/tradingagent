from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from invest_agent.backtest import BacktestConfig, CorporateAction, compare, run
from invest_agent.importers import ImportError_, read_holdings_csv
from invest_agent.marketdata import PriceBook, read_prices_parquet, write_prices_parquet
from invest_agent.schemas import FxRate, MarketObservation
from invest_agent.synthetic import generate

TOR = ZoneInfo("America/Toronto")


class SpyBook(PriceBook):
    """Fails the test if any lookup returns data not yet available."""

    def latest(self, instrument_id, as_of):
        o = super().latest(instrument_id, as_of)
        assert o is None or o.available_at <= as_of, "look-ahead: observation not yet available"
        return o


@pytest.fixture(scope="module")
def data():
    return generate(date(2023, 1, 1), date(2025, 12, 31), seed=5)


def test_backtest_point_in_time_and_baselines(cfg, data):
    obs, fx = data
    bc = BacktestConfig(start=date(2023, 1, 3), end=date(2025, 12, 31), initial_cash=D("50000"),
                        monthly_contribution=D("500"))
    res = compare(cfg=bc, policy=cfg.policy, instruments=cfg.instruments, observations=obs, prices=SpyBook(obs, fx),
                  costs=cfg.costs)
    names = [r["strategy"] for r in res]
    assert names == ["baseline_band", "buy_and_hold", "contributions_only", "calendar_annual"]
    for r in res:
        assert r["trades"] > 0
        assert 0 <= r["max_drawdown_twr"] < 1
        assert r["mwr_annualised"] is not None
    base = res[0]
    assert base["constraint_breach_days"] == 0


def test_backtest_is_deterministic(cfg, data):
    obs, fx = data
    bc = BacktestConfig(start=date(2024, 1, 2), end=date(2024, 12, 31), initial_cash=D("20000"))
    a = run("x", cfg=bc, policy=cfg.policy, instruments=cfg.instruments, observations=obs, prices=PriceBook(obs, fx),
            costs=cfg.costs, mode="baseline")
    b = run("x", cfg=bc, policy=cfg.policy, instruments=cfg.instruments, observations=obs, prices=PriceBook(obs, fx),
            costs=cfg.costs, mode="baseline")
    assert a.values == b.values and a.trades == b.trades


def _bar(iid, d, o, h, lo, c, vol="1000000"):
    close = datetime.combine(d, time(16), TOR)
    return MarketObservation(instrument_id=iid, observed_at=close.astimezone(UTC),
                             available_at=(close + timedelta(hours=2)).astimezone(UTC), ingested_at=close,
                             provider="t", dataset_version="t", currency="CAD", open=o, high=h, low=lo, close=c,
                             volume=vol)


def _tiny_world(cfg, bars):
    t = datetime(2020, 1, 1, tzinfo=UTC)
    fx = [FxRate(base="USD", quote="CAD", rate="1.3", observed_at=t, available_at=t, provider="t")]
    pol = cfg.policy.model_copy(update={"targets": {"HYP-CA-EQ": D("0.95")}, "max_weight": {}, "cash_target": D("0.05"),
                                        "min_order_notional": D("10")})
    return pol, PriceBook(bars, fx)


def test_limit_not_filled_just_because_low_crossed(cfg):
    d1, d2 = date(2025, 2, 27), date(2025, 3, 3)  # d2 is the first trading day of a month (review day)
    # Day 2 opens far above the limit (prev close 10 * 1.0025) and only the intraday LOW touches it.
    bars = [_bar("HYP-CA-EQ", d1, "10", "10", "10", "10"), _bar("HYP-CA-EQ", d2, "10.50", "10.60", "9.00", "10.40")]
    pol, pb = _tiny_world(cfg, bars)
    bc = BacktestConfig(start=d1, end=d2, initial_cash=D("10000"))
    r = run("t", cfg=bc, policy=pol, instruments=cfg.instruments, observations=bars, prices=pb, costs=cfg.costs,
            mode="baseline")
    assert r.trades == 0 and r.unfilled_or_partial >= 1


def test_volume_cap_produces_partial_fill(cfg):
    d0, d1 = date(2025, 2, 28), date(2025, 3, 3)
    bars = [_bar("HYP-CA-EQ", d0, "10", "10", "10", "10"), _bar("HYP-CA-EQ", d1, "10", "10", "10", "10", vol="2000")]
    pol, pb = _tiny_world(cfg, bars)
    bc = BacktestConfig(start=d0, end=d1, initial_cash=D("10000"))
    r = run("t", cfg=bc, policy=pol, instruments=cfg.instruments, observations=bars, prices=pb, costs=cfg.costs,
            mode="baseline")
    assert r.trades == 1 and r.unfilled_or_partial == 1  # 5% of 2000 = 100 units max


def test_split_preserves_value(cfg):
    d0, d1, d2 = date(2025, 2, 28), date(2025, 3, 3), date(2025, 3, 4)
    bars = [_bar("HYP-CA-EQ", d0, "10", "10", "10", "10"), _bar("HYP-CA-EQ", d1, "10", "10", "10", "10"),
            _bar("HYP-CA-EQ", d2, "5", "5", "5", "5")]
    pol, pb = _tiny_world(cfg, bars)
    bc = BacktestConfig(start=d0, end=d2, initial_cash=D("10000"))
    r = run("t", cfg=bc, policy=pol, instruments=cfg.instruments, observations=bars, prices=pb, costs=cfg.costs,
            mode="baseline", actions=[CorporateAction("HYP-CA-EQ", d2, "SPLIT", D("2"))])
    assert abs(r.values[-1] - r.values[-2]) < D("0.01")


def test_parquet_round_trip_is_exact(tmp_path, data):
    obs = data[0][:50]
    p = tmp_path / "p.parquet"
    write_prices_parquet(p, obs)
    back = read_prices_parquet(p, datetime.now(UTC))
    assert [o.content_hash for o in back] == [o.content_hash for o in obs]
    assert back[0].close == obs[0].close


def test_pricebook_point_in_time(data):
    obs, fx = data
    pb = PriceBook(obs, fx)
    o = obs[0]
    assert pb.latest(o.instrument_id, o.available_at - timedelta(seconds=1)) is None
    assert pb.latest(o.instrument_id, o.available_at) == o


def test_holdings_import_requires_exchange_not_just_ticker(cfg, tmp_path):
    f = tmp_path / "h.csv"
    f.write_text("symbol,exchange,quantity,currency\nHCEQ,SIM,10,CAD\nHCEQ,OTHER,5,CAD\nCASH,,100,CAD\n")
    imp = read_holdings_csv(f, cfg.instruments)
    assert imp.positions == {"HYP-CA-EQ": D("10")} and len(imp.unknown_rows) == 1
    g = tmp_path / "g.csv"
    g.write_text("ticker,qty\nHCEQ,1\n")
    with pytest.raises(ImportError_):
        read_holdings_csv(g, cfg.instruments)
