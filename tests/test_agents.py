"""Multi-agent prototype: profit detector honesty, no look-ahead, risk authority, tax manager."""

from __future__ import annotations

import json
import random
from datetime import UTC, date, datetime, time
from decimal import Decimal as D

import pytest

from invest_agent.agents.demo import build_and_run
from invest_agent.agents.edge import EdgeConfig, Verdict, evaluate
from invest_agent.agents.signals import (TOR, Bar, EventCalendar, Event, STRATEGIES, bars_as_of,
                                         planted_trend_series, run_rule, tsmom_60)
from invest_agent.agents.team import (DataResearchAgent, InstrumentBrief, OrderIntent, PortfolioManagerAgent,
                                      ResearchBrief, RiskComplianceAgent, RiskLimits, Signal, TaxManagerAgent)
from invest_agent.marketdata import PriceBook
from invest_agent.research import Budget
from invest_agent.schemas import AccountType, Outcome, Side
from invest_agent.tax_reserve import TaxProfile


def _random_walk(n, seed):
    rng = random.Random(seed)
    return [rng.gauss(0.0003, 0.01) for _ in range(n)]


def test_detector_rarely_finds_edge_in_pure_noise():
    """Across many random-walk 'strategies', false positives must be rare (multiple testing control)."""
    false_pos = 0
    for seed in range(40):
        asset = _random_walk(800, seed)
        rng = random.Random(1000 + seed)
        expo = [float(rng.random() < 0.5) for _ in asset]
        net = [e * r for e, r in zip(expo, asset)]
        rep = evaluate(f"noise{seed}", net, asset, expo, trades=200, n_trials=40, cfg=EdgeConfig(random_controls=100))
        false_pos += rep.verdict is Verdict.CANDIDATE_EDGE
    assert false_pos <= 1


def test_detector_requires_evidence():
    rep = evaluate("short", [0.01] * 50, [0.01] * 50, [1.0] * 50, trades=2, n_trials=1)
    assert rep.verdict is Verdict.INSUFFICIENT_EVIDENCE


def test_detector_finds_planted_trend_and_rejects_noise():
    start, end = date(2022, 1, 3), date(2026, 10, 22)
    obs = planted_trend_series("T", start, end, seed=8)
    bars = bars_as_of(PriceBook(obs, []), "T", datetime.combine(end, time(23), TOR))
    s = run_rule(tsmom_60, bars, 0.001)
    # Few position changes: the default evidence floor (30 trades) refuses to judge...
    assert evaluate("tsmom:T", s.net, s.asset, s.exposure, s.trades, n_trials=12).verdict is Verdict.INSUFFICIENT_EVIDENCE
    # ...and with a lower floor the planted timing edge is detected after multiple-testing correction.
    rep = evaluate("tsmom:T", s.net, s.asset, s.exposure, s.trades, n_trials=12, cfg=EdgeConfig(min_trades=10))
    assert rep.verdict is Verdict.CANDIDATE_EDGE and rep.p_random_control < 0.05


def test_rules_cannot_see_the_future():
    rng = random.Random(3)
    closes = [20.0]
    for _ in range(300):
        closes.append(closes[-1] * (1 + rng.gauss(0, 0.01)))
    for name, rule in STRATEGIES.items():
        before = [rule(closes, i, 0.0) for i in range(250)]
        altered = closes[:251] + [c * 3 for c in closes[251:]]  # change only the future
        after = [rule(altered, i, 0.0) for i in range(250)]
        assert before == after, name


def test_strategy_returns_are_lagged_one_bar():
    bars = [Bar(date(2025, 1, d), o, o, datetime(2025, 1, d, 23, tzinfo=UTC)) for d, o in
            [(2, 10.0), (3, 11.0), (6, 12.1), (7, 13.31)]]
    s = run_rule(lambda c, i, p: 1.0, bars, 0.0)
    # signal on day 0 earns open(day2)/open(day1)-1 = 12.1/11 - 1, never day 0's own move
    assert s.net[0] == pytest.approx(0.1)


def _brief(caution=None, px=20.0):
    return ResearchBrief(datetime(2026, 10, 1, tzinfo=UTC),
                         {"A": InstrumentBrief(px, 0.0, 0.01, 300, 1.0), "B": InstrumentBrief(px, 0, 0.01, 300, 1)},
                         caution or {}, [])


def test_risk_blocks_active_strategy_in_tfsa():
    risk = RiskComplianceAgent(RiskLimits(account_type=AccountType.TFSA))
    d = risk.review_signals([Signal("s", "A", 1.0, "LIVE_PAPER")], _brief(), paused=None)
    assert d[0].outcome is Outcome.BLOCK and "NON_REGISTERED" in d[0].reasons[0]


def test_caution_blocks_entries_but_never_exits_and_shadow_is_ignored():
    risk = RiskComplianceAgent(RiskLimits())
    brief = _brief({"A": ["EVENT_BLACKOUT:EARNINGS:2026-10-02"]})
    d = risk.review_signals([Signal("s", "A", 1.0, "LIVE_PAPER"), Signal("s", "A", 0.0, "LIVE_PAPER"),
                             Signal("x", "B", 1.0, "SHADOW")], brief, paused=None)
    assert [x.outcome for x in d] == [Outcome.BLOCK, Outcome.ALLOW]


def test_pre_trade_checks():
    risk = RiskComplianceAgent(RiskLimits(max_orders_per_day=5))
    orders = [OrderIntent("A", Side.BUY, D("1"), D("20"), ""), OrderIntent("A", Side.SELL, D("1"), D("20"), ""),
              OrderIntent("B", Side.BUY, D("0.5"), D("20"), ""), OrderIntent("C", Side.SELL, D("5"), D("20"), ""),
              OrderIntent("D", Side.BUY, D("3"), D("20"), "")]
    ok, notes = risk.check_orders(orders, equity=D("100"), spendable=D("50"), holdings={"C": D("1")})
    assert ok == []
    text = " ".join(notes)
    for frag in ("wash-trade", "whole shares", "no shorting", "above 0.5 of equity", "daily loss limit not set"):
        assert frag in text


def test_pm_whole_shares_and_tiny_capital():
    pm = PortfolioManagerAgent(D("0.5"))
    orders, notes = pm.plan([Signal("s", "A", 1.0, "LIVE_PAPER")], _brief(px=30.0), {}, D("50"))
    assert orders == [] and "cannot buy one share" in notes[0]
    orders, _ = pm.plan([Signal("s", "A", 1.0, "LIVE_PAPER")], _brief(px=10.0), {}, D("50"))
    assert orders[0].quantity == D("2")


def test_tax_manager_average_cost_and_set_aside():
    t = TaxManagerAgent(TaxProfile(year=2026, province="ON", other_income_estimate=D("5000"),
                                   provincial_marginal_rate=D("0.0505"), floor_rate=D("0.25")))
    t.on_fill(date(2026, 3, 2), "A", Side.BUY, D("10"), D("10"), D("0"))
    t.on_fill(date(2026, 3, 3), "A", Side.BUY, D("10"), D("12"), D("0"))
    t.on_fill(date(2026, 3, 9), "A", Side.SELL, D("10"), D("13"), D("0"))
    assert t.realized[0][1] == D("20")  # (13 - 11 avg) * 10
    m = t.month_end(date(2026, 3, 31))
    assert m["set_aside_now"] == "5.00" and t.reserve == D("5.00")
    assert t.month_end(date(2026, 4, 30))["set_aside_now"] == "0.00"


class _Reader:
    def __init__(self, out):
        self.out = out

    def estimate_cost_cad(self, prompt):
        return D("0")

    def complete(self, prompt):
        return self.out


def test_llm_readers_can_only_add_caution_by_consensus():
    end = date(2026, 10, 22)
    obs = planted_trend_series("A", date(2025, 1, 2), end)
    cal = EventCalendar([Event(date(2027, 1, 1), "FOMC", None, "t", datetime(2026, 1, 1, tzinfo=UTC))])
    watch = json.dumps({"summary": "x", "subject_instrument_ids": ["A"],
                        "suggestions": [{"topic": "WATCH", "text": "lawsuit reported"}]})
    evil = json.dumps({"summary": "x", "orders": [{"side": "BUY", "quantity": 1000}]})
    as_of = datetime.combine(end, time(18, 30), TOR)
    one = DataResearchAgent(PriceBook(obs, []), cal, ["A"], readers=[_Reader(watch), _Reader(evil)],
                            budget=Budget(D("1")))
    b = one.brief(as_of, None)
    assert "A" not in b.caution and any(s.startswith("REJECTED") for s in b.llm_status)
    two = DataResearchAgent(PriceBook(obs, []), cal, ["A"], readers=[_Reader(watch), _Reader(watch)],
                            budget=Budget(D("1")))
    assert any("LLM_CONSENSUS_CAUTION" in c for c in two.brief(as_of, None).caution["A"])


@pytest.mark.slow
def test_end_to_end_noise_stays_in_cash_and_planted_edge_trades():
    noise = build_and_run(start=date(2023, 1, 2), end=date(2025, 12, 31), trade_from=date(2025, 1, 2),
                          capital=D("2000"))
    assert noise.trades == 0 and all(e.verdict is not Verdict.CANDIDATE_EDGE for e in noise.edge_reports)
    tfsa = build_and_run(start=date(2022, 1, 3), end=date(2025, 12, 31), trade_from=date(2025, 1, 2),
                         capital=D("2000"), planted_edge=True, account_type=AccountType.TFSA)
    assert tfsa.trades == 0 and tfsa.blocked.get("ACTIVE_STRATEGY_REQUIRES_NON_REGISTERED_ACCOUNT (TFSA business-income risk)")
