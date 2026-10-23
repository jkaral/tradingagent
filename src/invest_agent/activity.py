"""Factual activity statistics.

These numbers describe what happened. They are inputs for your own review and
for a tax professional; they are NOT a CRA test, a safe harbour or an
"audit-risk score", and no threshold here changes how activity is taxed.
The "short round trip" window is a descriptive parameter you choose.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .money import ZERO


@dataclass(frozen=True)
class Trade:
    account_id: str
    instrument_id: str
    side: str  # BUY/SELL
    trade_date: date
    quantity: Decimal
    notional_cad: Decimal


@dataclass
class ActivityReport:
    period_start: date
    period_end: date
    trade_count: int
    buys: int
    sells: int
    trades_by_month: dict[str, int]
    gross_traded_cad: Decimal
    mean_portfolio_value_cad: Decimal | None
    turnover: Decimal | None  # gross traded / mean value over period
    holding_days_of_units_sold: dict[str, Decimal]  # bucket -> units (operational oldest-first matching)
    short_round_trips: list[str]
    round_trip_window_days: int
    negative_cash_days: int
    margin_or_borrowing_used: str
    policy_exceptions: int
    notes: list[str] = field(default_factory=list)


BUCKETS = [(0, 0, "same day"), (1, 30, "1-30d"), (31, 182, "31-182d"), (183, 365, "183-365d"),
           (366, 10**6, ">365d")]


def _bucket(days: int) -> str:
    for lo, hi, name in BUCKETS:
        if lo <= days <= hi:
            return name
    return "unknown"


def build(trades: list[Trade], *, start: date, end: date, mean_value_cad: Decimal | None,
          round_trip_window_days: int = 30, negative_cash_days: int = 0, policy_exceptions: int = 0,
          opening_lots: dict[str, list[tuple[date, Decimal]]] | None = None) -> ActivityReport:
    in_period = [t for t in trades if start <= t.trade_date <= end]
    by_month = Counter(f"{t.trade_date:%Y-%m}" for t in in_period)
    gross = sum((abs(t.notional_cad) for t in in_period), ZERO)
    lots: dict[str, list[list]] = defaultdict(list)
    for iid, items in (opening_lots or {}).items():
        lots[iid].extend([d, q] for d, q in items)
    buckets: dict[str, Decimal] = defaultdict(lambda: ZERO)
    notes: list[str] = []
    for t in sorted(trades, key=lambda x: (x.trade_date, x.side != "BUY")):
        if t.side == "BUY":
            lots[t.instrument_id].append([t.trade_date, t.quantity])
            continue
        need = t.quantity
        for lot in lots[t.instrument_id]:
            if need == ZERO:
                break
            take = min(lot[1], need)
            if take > ZERO and start <= t.trade_date <= end:
                buckets[_bucket((t.trade_date - lot[0]).days)] += take
            lot[1] -= take
            need -= take
        if need > ZERO and start <= t.trade_date <= end:
            buckets["unknown acquisition date"] += need
            notes.append(f"{t.instrument_id} {t.trade_date}: {need} units sold without known acquisition date")
    # Short round trips: a sell of an instrument with a buy of the same instrument in the
    # preceding window (or a buy following a sell within the window).
    trips = []
    for s in (t for t in in_period if t.side == "SELL"):
        near = [b for b in trades if b.side == "BUY" and b.instrument_id == s.instrument_id
                and abs((s.trade_date - b.trade_date).days) <= round_trip_window_days]
        if near:
            trips.append(f"{s.instrument_id} sold {s.trade_date} with buy(s) on "
                         + ", ".join(sorted({str(b.trade_date) for b in near})))
    return ActivityReport(
        period_start=start, period_end=end, trade_count=len(in_period),
        buys=sum(1 for t in in_period if t.side == "BUY"), sells=sum(1 for t in in_period if t.side == "SELL"),
        trades_by_month=dict(sorted(by_month.items())), gross_traded_cad=gross,
        mean_portfolio_value_cad=mean_value_cad,
        turnover=(gross / mean_value_cad) if mean_value_cad else None,
        holding_days_of_units_sold=dict(buckets), short_round_trips=trips,
        round_trip_window_days=round_trip_window_days, negative_cash_days=negative_cash_days,
        margin_or_borrowing_used="none supported by this system (long-only, no margin)"
        if negative_cash_days == 0 else f"negative cash observed on {negative_cash_days} day(s) - review",
        policy_exceptions=policy_exceptions, notes=notes,
    )


def last_12_months(end: date) -> tuple[date, date]:
    return end - timedelta(days=364), end
