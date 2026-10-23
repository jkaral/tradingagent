"""Market data: point-in-time lookup, validation, CSV and Parquet I/O.

Point-in-time rule: a query "as of t" may only see observations whose
``available_at <= t``. ``observed_at`` (when the price happened) is kept
separately and is what freshness limits are measured against.
"""

from __future__ import annotations

import bisect
import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from .money import ONE, to_decimal
from .schemas import FxRate, MarketObservation


@dataclass
class _Series:
    times: list[datetime]
    items: list


class PriceBook:
    def __init__(self, observations: list[MarketObservation] = (), fx: list[FxRate] = ()):
        self._obs: dict[str, _Series] = {}
        self._fx: dict[tuple[str, str], _Series] = {}
        for o in observations:
            self.add(o)
        for f in fx:
            self.add_fx(f)

    @staticmethod
    def _insert(series: _Series, t: datetime, item) -> None:
        i = bisect.bisect_right(series.times, t)
        series.times.insert(i, t)
        series.items.insert(i, item)

    def add(self, o: MarketObservation) -> None:
        s = self._obs.setdefault(o.instrument_id, _Series([], []))
        self._insert(s, o.available_at, o)

    def add_fx(self, f: FxRate) -> None:
        s = self._fx.setdefault((f.base, f.quote), _Series([], []))
        self._insert(s, f.available_at, f)

    def latest(self, instrument_id: str, as_of: datetime) -> MarketObservation | None:
        s = self._obs.get(instrument_id)
        if not s:
            return None
        i = bisect.bisect_right(s.times, as_of)
        return s.items[i - 1] if i else None

    def latest_fx(self, base: str, quote: str, as_of: datetime) -> FxRate | None:
        s = self._fx.get((base, quote))
        if not s:
            return None
        i = bisect.bisect_right(s.times, as_of)
        return s.items[i - 1] if i else None

    def fx_rate(self, from_ccy: str, to_ccy: str, as_of: datetime) -> Decimal | None:
        """Units of ``to_ccy`` per unit of ``from_ccy``, point-in-time."""
        if from_ccy == to_ccy:
            return ONE
        direct = self.latest_fx(from_ccy, to_ccy, as_of)
        if direct is not None:
            return direct.rate
        inverse = self.latest_fx(to_ccy, from_ccy, as_of)
        if inverse is not None:
            return ONE / inverse.rate
        return None

    def fx_observed_at(self, from_ccy: str, to_ccy: str, as_of: datetime) -> datetime | None:
        if from_ccy == to_ccy:
            return as_of
        f = self.latest_fx(from_ccy, to_ccy, as_of) or self.latest_fx(to_ccy, from_ccy, as_of)
        return f.observed_at if f else None

    def instruments(self) -> list[str]:
        return sorted(self._obs)

    def history(self, instrument_id: str, as_of: datetime) -> list[MarketObservation]:
        s = self._obs.get(instrument_id)
        if not s:
            return []
        i = bisect.bisect_right(s.times, as_of)
        return list(s.items[:i])


def validate_series(observations: list[MarketObservation], max_gap_days: int = 7) -> list[str]:
    """Data-quality findings for one instrument's series (sorted by observed_at)."""
    problems: list[str] = []
    seen: set = set()
    obs = sorted(observations, key=lambda o: o.observed_at)
    for prev, cur in zip(obs, obs[1:]):
        if (cur.observed_at - prev.observed_at).days > max_gap_days:
            problems.append(f"GAP:{cur.instrument_id}:{prev.observed_at.date()}..{cur.observed_at.date()}")
        if prev.close and abs(cur.close / prev.close - ONE) > Decimal("0.4"):
            problems.append(f"JUMP_GT_40PCT:{cur.instrument_id}:{cur.observed_at.date()} (check corporate actions)")
    for o in obs:
        key = (o.instrument_id, o.observed_at, o.provider)
        if key in seen:
            problems.append(f"DUPLICATE:{o.instrument_id}:{o.observed_at.isoformat()}")
        seen.add(key)
        if o.adjustment.value != "RAW":
            problems.append(f"ADJUSTED_SERIES:{o.instrument_id} (execution/valuation should use RAW prices)")
            break
    return problems


# ---------------------------------------------------------------------------
# CSV / Parquet
# ---------------------------------------------------------------------------

PRICE_COLUMNS = [
    "instrument_id", "observed_at", "available_at", "currency", "open", "high", "low",
    "close", "volume", "bid", "ask", "provider", "dataset_version", "adjustment", "quality_flags",
]


def _dt(s: str) -> datetime:
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        raise ValueError(f"timestamp without timezone: {s!r}")
    return dt.astimezone(UTC)


def _opt(v: str | None) -> Decimal | None:
    return None if v in (None, "") else to_decimal(v)


def read_prices_csv(path: str | Path, ingested_at: datetime) -> list[MarketObservation]:
    out = []
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out.append(
                MarketObservation(
                    instrument_id=row["instrument_id"],
                    observed_at=_dt(row["observed_at"]),
                    available_at=_dt(row["available_at"]),
                    ingested_at=ingested_at,
                    provider=row["provider"],
                    dataset_version=row["dataset_version"],
                    adjustment=row.get("adjustment") or "RAW",
                    currency=row["currency"],
                    open=_opt(row.get("open")),
                    high=_opt(row.get("high")),
                    low=_opt(row.get("low")),
                    close=to_decimal(row["close"]),
                    volume=_opt(row.get("volume")),
                    bid=_opt(row.get("bid")),
                    ask=_opt(row.get("ask")),
                    quality_flags=tuple(f for f in (row.get("quality_flags") or "").split(";") if f),
                )
            )
    return out


def read_fx_csv(path: str | Path) -> list[FxRate]:
    out = []
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            out.append(
                FxRate(
                    base=row["base"],
                    quote=row["quote"],
                    rate=to_decimal(row["rate"]),
                    observed_at=_dt(row["observed_at"]),
                    available_at=_dt(row["available_at"]),
                    provider=row["provider"],
                )
            )
    return out


def write_prices_csv(path: str | Path, observations: list[MarketObservation]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=PRICE_COLUMNS)
        w.writeheader()
        for o in observations:
            w.writerow({
                "instrument_id": o.instrument_id,
                "observed_at": o.observed_at.isoformat(),
                "available_at": o.available_at.isoformat(),
                "currency": o.currency,
                "open": "" if o.open is None else str(o.open),
                "high": "" if o.high is None else str(o.high),
                "low": "" if o.low is None else str(o.low),
                "close": str(o.close),
                "volume": "" if o.volume is None else str(o.volume),
                "bid": "" if o.bid is None else str(o.bid),
                "ask": "" if o.ask is None else str(o.ask),
                "provider": o.provider,
                "dataset_version": o.dataset_version,
                "adjustment": o.adjustment.value,
                "quality_flags": ";".join(o.quality_flags),
            })


def write_prices_parquet(path: str | Path, observations: list[MarketObservation]) -> None:
    """Decimals are written as strings so Parquet round-trips them exactly."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    cols: dict[str, list] = defaultdict(list)
    for o in observations:
        cols["instrument_id"].append(o.instrument_id)
        cols["observed_at"].append(o.observed_at)
        cols["available_at"].append(o.available_at)
        cols["currency"].append(o.currency)
        for k in ("open", "high", "low", "close", "volume", "bid", "ask"):
            v = getattr(o, k)
            cols[k].append(None if v is None else str(v))
        cols["provider"].append(o.provider)
        cols["dataset_version"].append(o.dataset_version)
        cols["adjustment"].append(o.adjustment.value)
        cols["quality_flags"].append(list(o.quality_flags))
        cols["content_hash"].append(o.content_hash)
    schema = pa.schema(
        [("instrument_id", pa.string()), ("observed_at", pa.timestamp("us", tz="UTC")),
         ("available_at", pa.timestamp("us", tz="UTC")), ("currency", pa.string())]
        + [(k, pa.string()) for k in ("open", "high", "low", "close", "volume", "bid", "ask")]
        + [("provider", pa.string()), ("dataset_version", pa.string()),
           ("adjustment", pa.string()), ("quality_flags", pa.list_(pa.string())), ("content_hash", pa.string())]
    )
    pq.write_table(pa.table(dict(cols), schema=schema), str(path))


def read_prices_parquet(path: str | Path, ingested_at: datetime) -> list[MarketObservation]:
    import pyarrow.parquet as pq

    t = pq.read_table(str(path)).to_pylist()
    out = []
    for r in t:
        o = MarketObservation(
            instrument_id=r["instrument_id"], observed_at=r["observed_at"], available_at=r["available_at"],
            ingested_at=ingested_at, provider=r["provider"], dataset_version=r["dataset_version"],
            adjustment=r["adjustment"], currency=r["currency"], quality_flags=tuple(r.get("quality_flags") or ()),
            **{k: _opt(r[k]) for k in ("open", "high", "low", "volume", "bid", "ask")},
            close=to_decimal(r["close"]),
        )
        if r.get("content_hash") and r["content_hash"] != o.content_hash:
            raise ValueError(f"content hash mismatch for {o.instrument_id} {o.observed_at}")
        out.append(o)
    return out
