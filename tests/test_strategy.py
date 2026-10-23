from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from invest_agent.lots import OperationalLot
from invest_agent.marketdata import PriceBook
from invest_agent.money import ZERO, is_multiple_of
from invest_agent.portfolio import Holding, PortfolioState, value_portfolio
from invest_agent.schemas import FxRate, MarketObservation, Side
from invest_agent.strategy import plan

NOW = datetime(2026, 10, 23, 13, 0, tzinfo=UTC)


def book(prices: dict[str, str], usdcad="1.40") -> PriceBook:
    t = NOW - timedelta(hours=12)
    obs = [MarketObservation(instrument_id=k, observed_at=t, available_at=t, ingested_at=t, provider="t",
                             dataset_version="1", currency="USD" if k == "HYP-US-EQ" else "CAD", close=v,
                             bid=str(D(v) - D("0.01")), ask=str(D(v) + D("0.01")), volume="100000")
           for k, v in prices.items()]
    fx = [FxRate(base="USD", quote="CAD", rate=usdcad, observed_at=t, available_at=t, provider="t")]
    return PriceBook(obs, fx)


PRICES = {"HYP-CA-EQ": "30", "HYP-US-EQ": "50", "HYP-INTL-EQ": "25", "HYP-CA-BOND": "20"}


def state(cash: str, **qty) -> PortfolioState:
    m = {"ca": "HYP-CA-EQ", "us": "HYP-US-EQ", "intl": "HYP-INTL-EQ", "bond": "HYP-CA-BOND"}
    return PortfolioState("a", "s", NOW, {m[k]: Holding(m[k], D(v)) for k, v in qty.items()}, {"CAD": D(cash)})


def run(cfg, st_, lots=(), policy=None, prices=PRICES):
    pb = book(prices)
    val = value_portfolio(st_, cfg.instruments, pb, "CAD", NOW)
    return val, plan(state=st_, valuation=val, instruments=cfg.instruments, policy=policy or cfg.policy, prices=pb,
                     lots=list(lots), costs=cfg.costs, decision_time=NOW)


def test_zero_value_portfolio_is_explicit_no_action(cfg):
    val, r = run(cfg, state("0"))
    assert not val.valid and r.trades == [] and r.no_action_reason.startswith("INVALID_VALUATION")


def test_missing_price_invalidates_valuation(cfg):
    val, r = run(cfg, state("1000", ca="10"), prices={"HYP-US-EQ": "50"})
    assert not val.valid and "MISSING_PRICE:HYP-CA-EQ" in val.problems and not r.trades


def test_cash_goes_to_shortfalls_without_selling(cfg):
    val, r = run(cfg, state("10000", ca="300", us="60", intl="100", bond="100"))
    assert r.trades and all(t.side is Side.BUY for t in r.trades)
    spent = sum((t.est_notional_base for t in r.trades), ZERO)
    assert spent <= r.deployable_cash


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(cash=st.integers(0, 200_000), ca=st.integers(0, 3000), us=st.integers(0, 1500), intl=st.integers(0, 3000),
       bond=st.integers(0, 3000))
def test_buys_never_exceed_deployable_cash_or_shortfall(cfg, cash, ca, us, intl, bond):
    s = state(str(cash), ca=str(ca), us=str(us), intl=str(intl), bond=str(bond))
    val, r = run(cfg, s, policy=cfg.policy.model_copy(update={"allow_rebalancing_sales": False}))
    if not val.valid:
        return
    buys = [t for t in r.trades if t.side is Side.BUY]
    assert sum((t.est_notional_base for t in buys), ZERO) <= max(r.deployable_cash, ZERO)
    for t in buys:
        inst = cfg.instruments[t.instrument_id]
        assert is_multiple_of(t.quantity, inst.quantity_increment)
        shortfall = cfg.policy.targets[t.instrument_id] * val.total - val.values.get(t.instrument_id, ZERO)
        fx = D("1.40") if inst.currency == "USD" else D(1)
        assert t.quantity * t.reference_price * fx <= shortfall
        assert t.est_notional_base <= cfg.policy.max_order_notional
    assert not [t for t in r.trades if t.side is Side.SELL]


def test_sells_only_outside_band_and_only_when_allowed(cfg):
    heavy = state("2000", ca="1200", us="60", intl="100", bond="100")  # CA equity far overweight
    lots = [OperationalLot("L1", "HYP-CA-EQ", date(2024, 1, 1), D("1200"), D("1200"))]
    _, r = run(cfg, heavy, lots)
    sells = [t for t in r.trades if t.side is Side.SELL]
    assert len(sells) == 1 and sells[0].instrument_id == "HYP-CA-EQ"
    _, r2 = run(cfg, heavy, lots, policy=cfg.policy.model_copy(update={"allow_rebalancing_sales": False}))
    assert not [t for t in r2.trades if t.side is Side.SELL]


def test_within_band_no_sale(cfg):
    # CA eq slightly overweight (~31.7% vs 30%) but within the 5pp band
    val, r = run(cfg, state("2500", ca="620", us="250", intl="300", bond="625"),
                 [OperationalLot("L1", "HYP-CA-EQ", date(2024, 1, 1), D("620"), D("620"))])
    d = val.deviation(cfg.policy.targets)["HYP-CA-EQ"]
    assert ZERO < d <= cfg.policy.rebalance_band_abs
    assert not [t for t in r.trades if t.side is Side.SELL]


def test_holding_period_limits_sale(cfg):
    heavy = state("2000", ca="1200", us="60", intl="100", bond="100")
    lots = [OperationalLot("L1", "HYP-CA-EQ", NOW.date() - timedelta(days=3), D("1200"), D("1200"))]
    _, r = run(cfg, heavy, lots)
    assert not [t for t in r.trades if t.side is Side.SELL]
    assert any(n.startswith("HOLDING_PERIOD_LIMITS_SALE") for n in r.notes)


def test_holdings_outside_universe_are_flagged_not_sold(cfg):
    s = PortfolioState("a", "s", NOW, {"HYP-CA-EQ": Holding("HYP-CA-EQ", D("10")),
                                       "HYP-US-EQ": Holding("HYP-US-EQ", D("1"))}, {"CAD": D("100")})
    pol = cfg.policy.model_copy(update={"targets": {"HYP-CA-EQ": D("0.95")}, "max_weight": {}})
    _, r = run(cfg, s, policy=pol)
    assert any("HELD_OUTSIDE_APPROVED_UNIVERSE:HYP-US-EQ" in n for n in r.notes)
    assert not [t for t in r.trades if t.instrument_id == "HYP-US-EQ"]


def test_order_capped_not_split(cfg):
    pol = cfg.policy.model_copy(update={"max_order_notional": D("1000")})
    _, r = run(cfg, state("50000", ca="10"), policy=pol)
    per_inst = [t.instrument_id for t in r.trades]
    assert len(per_inst) == len(set(per_inst)), "never more than one order per instrument per review"
    assert all(t.est_notional_base <= D("1000") for t in r.trades)
