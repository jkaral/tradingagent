"""Known-answer tests for the trade plan, the reward-to-risk gate, plan exits and the decision-clock guard."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest

from invest_agent.agents.realsim import GuardedPriceBook, LookAheadError, _guard
from invest_agent.agents.signals import TOR, Bar, Event, EventCalendar
from invest_agent.agents.team import ResearchBrief, InstrumentBrief, RiskComplianceAgent, RiskLimits, Signal
from invest_agent.agents.tradeplan import (OpenPlan, PlanRules, TradePlan, base_rates, atr_series, build_plan,
                                           exit_check, gate, realized_r)
from invest_agent.schemas import MarketObservation, Outcome

D0 = date(2026, 1, 5)
EQUITY = Decimal("5000")
AS_OF = datetime.combine(D0 + timedelta(days=99), time(18, 30), TOR)


def bars(n=100, start=50.0, step=0.05, rng=0.6, volume=2_000_000.0):
    out = []
    for i in range(n):
        d = D0 + timedelta(days=i)
        c = start + step * i + (0.8 if i % 7 == 0 else -0.4 if i % 5 == 0 else 0.0)
        out.append(Bar(d, c - 0.1, c, datetime.combine(d, time(18), TOR), c + rng, c - rng, volume))
    return out


def plan(**kw):
    base = dict(instrument_id="X", decided_on=str(D0), data_through=str(D0), entry=100.0, stop=95.0, target=115.0,
                target_kind="STRUCTURE", reward_risk=3.0, risk_per_share=5.0, quantity=9, dollar_risk=45.0,
                risk_fraction=0.009, p_target=0.35, p_stop=0.5, p_timeout=0.15, expected_r=0.4,
                base_rate_samples=500, planned_exit_by=str(D0 + timedelta(days=32)), atr=2.0,
                avg_dollar_volume=5e6, order_participation=0.0002)
    base.update(kw)
    return TradePlan(**base)


R = PlanRules()
CAL = EventCalendar([])


def test_valid_plan_passes():
    assert gate(plan(), R, CAL, AS_OF, EQUITY) == []


def test_earnings_tomorrow_means_no_entry():
    cal = EventCalendar([Event(D0 + timedelta(days=1), "EARNINGS", "X", "test", datetime(2025, 12, 1, tzinfo=UTC))])
    assert any(r.startswith("EARNINGS_BEFORE_PLANNED_EXIT") for r in gate(plan(), R, cal, AS_OF, EQUITY))


def test_earnings_date_not_yet_published_is_not_used():
    # the date is announced AFTER the decision, so the gate must not know it (no look-ahead)
    cal = EventCalendar([Event(D0 + timedelta(days=1), "EARNINGS", "X", "test", AS_OF + timedelta(hours=1))])
    assert gate(plan(), R, cal, AS_OF, EQUITY) == []


def test_single_stock_without_known_earnings_date_is_rejected():
    rules = PlanRules(single_stocks=frozenset({"X"}))
    assert any(r.startswith("EARNINGS_DATE_UNKNOWN") for r in gate(plan(), rules, CAL, AS_OF, EQUITY))


def test_stop_wider_than_target_is_rejected():
    p = plan(stop=90.0, target=104.0, risk_per_share=10.0, reward_risk=0.4)
    assert any(r.startswith("REWARD_RISK_BELOW_MIN") for r in gate(p, R, CAL, AS_OF, EQUITY))


def test_no_stop_is_rejected():
    p = plan(stop=100.0, risk_per_share=0.0)
    assert "NO_STOP" in gate(p, R, CAL, AS_OF, EQUITY)


def test_risk_above_budget_is_rejected():
    p = plan(quantity=20, dollar_risk=100.0, risk_fraction=0.02)
    assert any(r.startswith("RISK_ABOVE_MAX") for r in gate(p, R, CAL, AS_OF, EQUITY))


def test_low_volume_is_rejected():
    assert any(r.startswith("LOW_LIQUIDITY") for r in gate(plan(avg_dollar_volume=50_000.0), R, CAL, AS_OF, EQUITY))
    assert any(r.startswith("ORDER_TOO_LARGE") for r in gate(plan(order_participation=0.05), R, CAL, AS_OF, EQUITY))


def test_no_plan_is_rejected():
    assert gate(None, R, CAL, AS_OF, EQUITY)[0].startswith("NO_PLAN")


def test_build_plan_sizes_to_risk_budget_and_is_complete():
    b = bars()
    p = build_plan("X", b, Decimal(str(b[-1].close)), EQUITY, EQUITY, 0.001, R, b[-1].day)
    assert p is not None and p.complete
    assert p.stop < p.entry < p.target
    assert p.dollar_risk <= float(EQUITY * R.max_risk_fraction) + 1e-9
    assert p.data_through == str(b[-1].day)
    assert abs(p.p_target + p.p_stop + p.p_timeout - 1) < 1e-9


def test_tiny_account_cannot_cover_one_share_of_risk():
    b = bars(start=400.0)
    p = build_plan("X", b, Decimal(str(b[-1].close)), Decimal("100"), Decimal("100"), 0.001, R, b[-1].day)
    assert any(r.startswith("RISK_BUDGET_TOO_SMALL") for r in gate(p, R, CAL, AS_OF, Decimal("100")))


def test_base_rates_use_only_completed_windows():
    b = bars()
    a = atr_series(b, 14)
    ref = base_rates(b, a, 2.0, 4.0, 20, 750)
    changed = b[:-1] + [Bar(b[-1].day, b[-1].open, b[-1].close * 3, b[-1].available_at, b[-1].close * 3,
                            b[-1].low, b[-1].volume)]
    # the newest bar can only END windows; a window must finish by the last bar, so earlier windows are unchanged
    pt, ps, pto, _, n = base_rates(changed, atr_series(changed, 14), 2.0, 4.0, 20, 750)
    assert n == ref[4]


def _op(entry_day=D0):
    return OpenPlan(plan(), entry_day, 100.0, 9)


def test_gap_through_stop_is_logged_as_loss_beyond_plan():
    op = _op()
    bar = Bar(D0 + timedelta(days=1), 90.0, 92.0, AS_OF, 93.0, 89.0, 1e6)
    reason, px, beyond = exit_check(op, bar, 0.0, 20)
    assert reason == "LOSS_BEYOND_PLAN" and beyond and px == 90.0
    assert realized_r(op, px) == pytest.approx(-2.0)  # lost 2R, twice what the plan allowed


def test_stop_and_target_in_same_bar_assumes_stop_first():
    reason, px, _ = exit_check(_op(), Bar(D0 + timedelta(days=1), 100.0, 101.0, AS_OF, 116.0, 94.0, 1e6), 0.0, 20)
    assert reason == "STOP" and px == 95.0


def test_target_and_time_stop():
    assert exit_check(_op(), Bar(D0 + timedelta(days=1), 101.0, 110.0, AS_OF, 115.5, 100.5, 1e6), 0.0, 20)[0] == "TARGET"
    op = _op()
    op.sessions = 20
    assert exit_check(op, Bar(D0 + timedelta(days=30), 101.0, 102.0, AS_OF, 103.0, 100.5, 1e6), 0.0, 20)[0] == "TIME_STOP"


def test_loss_limit_pause_blocks_entries_but_not_exits():
    brief = ResearchBrief(AS_OF, {"X": InstrumentBrief(100.0, 0.0, 0.01, 100, 1.0)}, {}, [])
    risk = RiskComplianceAgent(RiskLimits())
    entry, exit_ = Signal("r", "X", 1.0, "LIVE_PAPER"), Signal("r", "X", 0.0, "LIVE_PAPER")
    out = risk.review_signals([entry, exit_], brief, paused="DAILY_LOSS_LIMIT")
    assert out[0].outcome is Outcome.BLOCK and out[1].outcome is Outcome.ALLOW


def test_decision_clock_guard_rejects_future_queries():
    t = datetime(2026, 1, 5, 21, tzinfo=UTC)
    o = MarketObservation(instrument_id="X", observed_at=t, available_at=t, ingested_at=t, provider="t",
                          dataset_version="t", currency="CAD", open=Decimal(1), close=Decimal(1))
    book = GuardedPriceBook([o])

    def leaky_decision(as_of):
        return book.history("X", as_of + timedelta(days=1))  # peeks at tomorrow

    with pytest.raises(LookAheadError):
        _guard(leaky_decision)(t)
    assert book.history("X", t + timedelta(days=1))  # outside a decision (execution) it is allowed
