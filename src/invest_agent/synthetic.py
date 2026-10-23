"""Deterministic SYNTHETIC market data for tests, demos and backtests.

The series are random walks with made-up parameters. They are not forecasts
and do not represent any real security; results on them demonstrate the
mechanics of the software only.
"""

from __future__ import annotations

import math
import random
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from .schemas import FxRate, MarketObservation

TORONTO = ZoneInfo("America/Toronto")

# instrument_id -> (currency, start price, annual drift, annual vol)
DEFAULT_SPECS = {
    "HYP-CA-EQ": ("CAD", "30.00", 0.06, 0.15),
    "HYP-US-EQ": ("USD", "50.00", 0.07, 0.17),
    "HYP-INTL-EQ": ("CAD", "25.00", 0.05, 0.16),
    "HYP-CA-BOND": ("CAD", "20.00", 0.025, 0.05),
}

# A small set of fixed synthetic "holidays" so the calendar is not just weekdays.
SYNTHETIC_HOLIDAYS = {(1, 1), (7, 1), (12, 25), (12, 26)}


def trading_days(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5 and (d.month, d.day) not in SYNTHETIC_HOLIDAYS:
            out.append(d)
        d += timedelta(days=1)
    return out


def _q(x: float, places: str = "0.01") -> Decimal:
    return Decimal(repr(x)).quantize(Decimal(places))


def generate(start: date, end: date, seed: int = 7, specs: dict | None = None,
             dataset_version: str = "synthetic-v1") -> tuple[list[MarketObservation], list[FxRate]]:
    rng = random.Random(seed)
    specs = specs or DEFAULT_SPECS
    days = trading_days(start, end)
    obs: list[MarketObservation] = []
    fx: list[FxRate] = []
    level = {k: float(v[1]) for k, v in specs.items()}
    usdcad = 1.30
    dt = 1 / 252
    ingested = datetime.now(UTC)
    for d in days:
        close_local = datetime.combine(d, time(16, 0), TORONTO)
        observed = close_local.astimezone(UTC)
        available = (close_local + timedelta(hours=2)).astimezone(UTC)  # EOD data published 2h after close
        usdcad *= math.exp(rng.gauss(0, 0.07 * math.sqrt(dt)))
        fx.append(FxRate(base="USD", quote="CAD", rate=_q(usdcad, "0.0001"), observed_at=observed,
                         available_at=available, provider="synthetic"))
        for iid, (ccy, _p0, mu, sigma) in specs.items():
            prev = level[iid]
            ret = (mu - 0.5 * sigma**2) * dt + sigma * math.sqrt(dt) * rng.gauss(0, 1)
            close = max(prev * math.exp(ret), 0.5)
            opn = max(prev * math.exp(sigma * math.sqrt(dt) * rng.gauss(0, 0.3)), 0.5)
            hi = max(opn, close) * (1 + abs(rng.gauss(0, 0.004)))
            lo = min(opn, close) * (1 - abs(rng.gauss(0, 0.004)))
            level[iid] = close
            half = close * 0.0004
            obs.append(MarketObservation(
                instrument_id=iid, observed_at=observed, available_at=available, ingested_at=ingested,
                provider="synthetic", dataset_version=dataset_version, currency=ccy,
                open=_q(opn), high=_q(hi), low=_q(lo), close=_q(close),
                volume=Decimal(int(200_000 * math.exp(rng.gauss(0, 0.3)))),
                bid=_q(close - half), ask=max(_q(close + half), _q(close - half) + Decimal("0.01")),
                quality_flags=("SYNTHETIC",),
            ))
    return obs, fx
