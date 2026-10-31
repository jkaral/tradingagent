from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

from invest_agent.scorecard import evaluate, load_criteria

PROFILE = Path(__file__).resolve().parents[1] / "config" / "owner-profile.toml"


def _series(daily: float, days: int, start: float = 1000.0, shock_day: int | None = None, shock: float = 0.0):
    dates = [date(2026, 1, 1) + timedelta(days=i) for i in range(days)]
    v, out = start, []
    for i in range(days):
        v *= 1 + daily + (shock if i == shock_day else 0.0)
        out.append(D(f"{v:.2f}"))
    return dates, out


def test_criteria_loaded_from_profile():
    c = load_criteria(PROFILE)
    assert (c.min_months, c.max_monthly_loss, c.max_drawdown, c.max_live_paper_gap) == (6, 0.10, 0.15, 0.05)
    assert c.benchmark == "VFV"


def test_looks_good_when_all_pass():
    dates, vals = _series(0.0006, 240)
    _, bench = _series(0.0003, 240)
    sc = evaluate(load_criteria(PROFILE), dates, vals, [D(0)] * 240, bench, paper_values=vals)
    assert sc.verdict == "LOOKS_GOOD" and sc.months >= 6


def test_bad_month_and_drawdown_fail():
    dates, vals = _series(0.0005, 240, shock_day=100, shock=-0.2)
    _, bench = _series(0.0003, 240)
    sc = evaluate(load_criteria(PROFILE), dates, vals, [D(0)] * 240, bench)
    assert sc.verdict == "LOOKS_BAD"
    failed = {r.name for r in sc.results if r.passed is False}
    assert {"no month worse than limit", "drawdown within limit"} <= failed


def test_too_short_and_deposits_do_not_count_as_returns():
    dates, vals = _series(0.0, 60)
    flows = [D(0)] * 60
    vals = [v + (D(500) if i >= 30 else D(0)) for i, v in enumerate(vals)]  # a deposit, not a gain
    flows[30] = D(500)
    _, bench = _series(0.0, 60)
    sc = evaluate(load_criteria(PROFILE), dates, vals, flows, bench)
    assert sc.verdict == "NOT_YET_MEASURABLE"
    assert "+0.0%/yr" in sc.results[0].measured
