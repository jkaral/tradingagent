"""Step 2 of the learning loop: classify WHY each losing trade lost (rules, not opinions).

Causes are checked in order; the first that applies wins:

    PROCESS    an order broke a limit it should have respected (a bug: fix the code, no challenger)
    DATA       data was stale or flagged at entry
    EXECUTION  fills cost much more than the cost model assumed
    EVENT      an earnings/Fed event fell inside the holding period, or a > 3-sigma overnight gap hit
    REGIME     the strategy's edge statistics decayed between entry and exit
    VARIANCE   the loss is within ~2 sigma of what the strategy's volatility implies: no lesson
    UNEXPLAINED  a large loss with no identified cause: needs human review

Only DATA, EXECUTION, EVENT and REGIME propose a challenger (a variant to test in shadow).
Winning trades are not mined for lessons: a win can be luck too.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .signals import EventCalendar

CAUSES = ("PROCESS", "DATA", "EXECUTION", "EVENT", "REGIME", "VARIANCE", "UNEXPLAINED")


@dataclass
class TradeContext:
    instrument_id: str
    entry_day: date
    entry_price: Decimal
    entry_reference: Decimal  # last close the decision used
    modeled_cost_fraction: Decimal  # half-spread + slippage assumed by the cost model
    caution_at_entry: list[str]
    vol_20d: float
    edge_net_at_entry: float | None
    edge_verdict_at_entry: str | None
    limit_breaches: list[str] = field(default_factory=list)


@dataclass
class ClosedTrade:
    ctx: TradeContext
    exit_day: date
    exit_price: Decimal
    exit_reference: Decimal
    pnl: Decimal
    edge_net_at_exit: float | None
    edge_verdict_at_exit: str | None
    max_overnight_gap: float  # largest |open/prev close - 1| during the hold


@dataclass
class PostMortem:
    instrument_id: str
    entry_day: date
    exit_day: date
    pnl: Decimal
    cause: str
    evidence: dict
    proposed_challenger: dict | None
    lesson: str


def classify(t: ClosedTrade, calendar: EventCalendar, *, execution_multiple: float = 2.0,
             gap_sigma: float = 3.0, variance_sigma: float = 2.0) -> PostMortem | None:
    if t.pnl >= 0:
        return None
    c = t.ctx
    days_held = max((t.exit_day - c.entry_day).days, 1)
    ret = float(t.exit_price / c.entry_price - 1)
    ev: dict = {"return": round(ret, 5), "days_held": days_held}

    def pm(cause: str, lesson: str, challenger: dict | None = None) -> PostMortem:
        return PostMortem(c.instrument_id, c.entry_day, t.exit_day, t.pnl, cause, ev, challenger, lesson)

    if c.limit_breaches:
        ev["breaches"] = c.limit_breaches
        return pm("PROCESS", "a limit was not enforced: fix the code and add a test; no strategy change")
    if any(x.startswith(("STALE_DATA", "INSUFFICIENT_HISTORY")) for x in c.caution_at_entry):
        ev["caution_at_entry"] = c.caution_at_entry
        return pm("DATA", "entered on stale or thin data", {"param": "research.max_stale_hours", "value": 48})
    entry_slip = float(c.entry_price / c.entry_reference - 1)
    exit_slip = float(1 - t.exit_price / t.exit_reference)
    modeled = float(c.modeled_cost_fraction)
    ev |= {"entry_slippage": round(entry_slip, 5), "exit_slippage": round(exit_slip, 5), "modeled": modeled}
    if entry_slip + exit_slip > execution_multiple * 2 * modeled and (entry_slip + exit_slip) > abs(ret) / 2:
        return pm("EXECUTION", "fills cost far more than modeled", {"param": "pm.limit_tolerance_bps", "value": 10})
    events = [e for e in calendar.events if c.entry_day <= e.day <= t.exit_day
              and e.instrument_id in (None, c.instrument_id)]
    daily_sd = max(c.vol_20d, 1e-6)
    if events or t.max_overnight_gap > gap_sigma * daily_sd:
        ev |= {"events": [f"{e.kind}:{e.day}" for e in events], "max_gap": round(t.max_overnight_gap, 5)}
        return pm("EVENT", "an event or large gap occurred while holding",
                  {"param": "research.earnings_window_days", "value": 5})
    if (c.edge_verdict_at_entry == "CANDIDATE_EDGE" and t.edge_verdict_at_exit != "CANDIDATE_EDGE") or (
            c.edge_net_at_entry is not None and t.edge_net_at_exit is not None
            and t.edge_net_at_exit < 0.5 * c.edge_net_at_entry):
        ev |= {"edge_at_entry": c.edge_net_at_entry, "edge_at_exit": t.edge_net_at_exit,
               "verdict_at_exit": t.edge_verdict_at_exit}
        return pm("REGIME", "the edge weakened during the trade", {"param": "council.approve_margin", "value": 1.5})
    expected_sd = daily_sd * math.sqrt(days_held * 5 / 7)  # trading days ~ 5/7 of calendar days
    ev["expected_sd"] = round(expected_sd, 5)
    if abs(ret) <= variance_sigma * expected_sd:
        return pm("VARIANCE", "loss within normal range for this volatility: nothing to learn")
    return pm("UNEXPLAINED", "large loss with no identified cause: review manually")


def summarize(pms: list[PostMortem]) -> dict[str, int]:
    out = {c: 0 for c in CAUSES}
    for p in pms:
        out[p.cause] += 1
    return {k: v for k, v in out.items() if v}
