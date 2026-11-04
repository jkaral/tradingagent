"""Point-in-time bars, event calendar and candidate strategies.

Timing convention (no look-ahead): a decision on day d uses closes up to and
including d (available after that close). The position is entered at the open
of d+1 and valued open-to-open, so day d's strategy return is
    exposure_d * (open_{d+2} / open_{d+1} - 1) - cost * |exposure_d - exposure_{d-1}|.
Strategies are fixed rules with no fitted parameters; the strategy builder
counts every rule it tries so the edge detector can correct for it.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from ..marketdata import PriceBook
from ..schemas import MarketObservation
from ..synthetic import trading_days

TOR = ZoneInfo("America/Toronto")


@dataclass(frozen=True)
class Bar:
    day: date
    open: float
    close: float
    available_at: datetime
    high: float | None = None
    low: float | None = None
    volume: float | None = None


def bars_as_of(prices: PriceBook, instrument_id: str, as_of: datetime) -> list[Bar]:
    """Daily bars visible at ``as_of`` (point-in-time). Floats are for statistics only."""
    out = []
    for o in prices.history(instrument_id, as_of):
        if o.open is None:
            continue
        out.append(Bar(o.observed_at.astimezone(TOR).date(), float(o.open), float(o.close), o.available_at,
                       None if o.high is None else float(o.high), None if o.low is None else float(o.low),
                       None if o.volume is None else float(o.volume)))
    return out


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Event:
    day: date
    kind: str  # EARNINGS, FOMC, CPI, ...
    instrument_id: str | None  # None = market-wide
    source: str  # where the date came from
    published_at: datetime  # when the date itself became known


class EventCalendar:
    def __init__(self, events: list[Event], earnings_window_days: int = 1):
        self.events = sorted(events, key=lambda e: e.day)
        self.earnings_window_days = earnings_window_days  # block entries this many days before earnings

    def known_as_of(self, as_of: datetime) -> list[Event]:
        return [e for e in self.events if e.published_at <= as_of]

    def blackout(self, instrument_id: str, day: date, as_of: datetime) -> list[Event]:
        """Events on ``day`` (or up to ``earnings_window_days`` before earnings) known by ``as_of``."""
        hits = []
        for e in self.known_as_of(as_of):
            if e.instrument_id not in (None, instrument_id):
                continue
            if e.day == day or (e.kind == "EARNINGS" and 0 < (e.day - day).days <= self.earnings_window_days):
                hits.append(e)
        return hits


def synthetic_calendar(start: date, end: date, instrument_ids: list[str]) -> EventCalendar:
    """SYNTHETIC dates (quarterly earnings ~ 25th of Jan/Apr/Jul/Oct, eight 'FOMC' days a year).
    Real use must load dates from issuer IR pages and federalreserve.gov."""
    ev = []
    for y in range(start.year, end.year + 1):
        for m in (1, 4, 7, 10):
            for iid in instrument_ids:
                d = date(y, m, 25)
                ev.append(Event(d, "EARNINGS", iid, "synthetic", datetime.combine(d - timedelta(days=30), time(), UTC)))
        for m in (1, 3, 5, 6, 7, 9, 10, 12):
            d = date(y, m, 18)
            ev.append(Event(d, "FOMC", None, "synthetic", datetime.combine(d - timedelta(days=60), time(), UTC)))
    return EventCalendar([e for e in ev if start <= e.day <= end])


# ---------------------------------------------------------------------------
# Strategies: closes (up to and including today) -> desired exposure for tomorrow
# ---------------------------------------------------------------------------

# A rule sees closes[0..i] (index i = today) and its previous exposure; it must not read past i.
Rule = Callable[[list[float], int, float], float]


def tsmom_60(c: list[float], i: int, prev: float) -> float:
    return 1.0 if i >= 60 and c[i] > c[i - 60] else 0.0


def reversal_1d(c: list[float], i: int, prev: float) -> float:
    if i < 21:
        return 0.0
    rets = [c[j] / c[j - 1] - 1 for j in range(i - 19, i + 1)]
    m = sum(rets) / len(rets)
    sd = math.sqrt(sum((r - m) ** 2 for r in rets) / (len(rets) - 1)) or 1e-9
    return 1.0 if rets[-1] < -1.5 * sd else 0.0


def breakout_20(c: list[float], i: int, prev: float) -> float:
    if i < 20:
        return 0.0
    if c[i] > max(c[i - 20:i]):
        return 1.0
    if prev > 0 and c[i] > sum(c[i - 9:i + 1]) / 10:
        return 1.0
    return 0.0


STRATEGIES: dict[str, Rule] = {"tsmom_60": tsmom_60, "reversal_1d": reversal_1d, "breakout_20": breakout_20}


@dataclass
class StrategySeries:
    net: list[float]
    asset: list[float]
    exposure: list[float]
    trades: int
    last_exposure: float  # desired exposure for the NEXT session


def run_rule(rule: Rule, bars: list[Bar], cost_per_change: float, *, instrument_id: str = "",
             calendar: EventCalendar | None = None, as_of: datetime | None = None) -> StrategySeries:
    closes = [b.close for b in bars]
    net, asset, expo = [], [], []
    prev, trades = 0.0, 0
    for d in range(len(bars)):
        e = rule(closes, d, prev)
        nxt_day = bars[d + 1].day if d + 1 < len(bars) else None
        if calendar is not None and nxt_day is not None and calendar.blackout(instrument_id, nxt_day,
                                                                             as_of or bars[d].available_at):
            e = 0.0
        if d + 2 < len(bars):
            r = bars[d + 2].open / bars[d + 1].open - 1
            net.append(e * r - cost_per_change * abs(e - prev))
            asset.append(r)
            expo.append(e)
            trades += int(e != prev)
        prev = e
    return StrategySeries(net, asset, expo, trades, prev)


# ---------------------------------------------------------------------------
# Synthetic data WITH a planted, persistent trend (to prove the detector can find one)
# ---------------------------------------------------------------------------


def planted_trend_series(instrument_id: str, start: date, end: date, seed: int = 99,
                         drift: float = 0.003, vol: float = 0.01, regime_days: int = 250) -> list[MarketObservation]:
    """Alternating up/down regimes (+/- ``drift`` per day, ``regime_days`` long), so buy-and-hold is
    roughly flat but a trend rule has a genuine timing edge. SYNTHETIC; exists only to test the detector."""
    rng = random.Random(seed)
    level, sign, out = 20.0, -1, []
    ingested = datetime.now(UTC)
    for i, d in enumerate(trading_days(start, end)):
        if i % regime_days == 0:
            sign = -sign
        opn = level * math.exp(rng.gauss(0, vol * 0.3))
        level = level * math.exp(sign * drift + rng.gauss(0, vol))
        close_local = datetime.combine(d, time(16), TOR)
        out.append(MarketObservation(
            instrument_id=instrument_id, observed_at=close_local.astimezone(UTC),
            available_at=(close_local + timedelta(hours=2)).astimezone(UTC), ingested_at=ingested,
            provider="synthetic-planted", dataset_version="planted-v1", currency="CAD",
            open=Decimal(f"{opn:.2f}"), high=Decimal(f"{max(opn, level) * 1.003:.2f}"),
            low=Decimal(f"{min(opn, level) * 0.997:.2f}"), close=Decimal(f"{level:.2f}"),
            volume=Decimal(200000), bid=Decimal(f"{level - 0.01:.2f}"), ask=Decimal(f"{level + 0.01:.2f}"),
            quality_flags=("SYNTHETIC",)))
    return out
