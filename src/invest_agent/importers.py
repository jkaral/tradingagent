"""Import user-provided account exports.

Wealthsimple offers manual exports (holdings report CSV, activity statement
CSV, monthly statement CSV; see docs/broker_feasibility.md). Their exact
column headers have NOT been verified here, so imports go through an explicit
column mapping that you confirm against your own file. The default mapping
matches this project's neutral sample format in ``examples/``.

Instruments are resolved by (symbol, exchange) to an internal instrument_id;
a bare ticker is never enough.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from .money import ZERO, to_decimal
from .schemas import Instrument


class ImportError_(ValueError):
    pass


@dataclass(frozen=True)
class HoldingsMapping:
    symbol: str = "symbol"
    exchange: str = "exchange"
    quantity: str = "quantity"
    currency: str = "currency"
    cash_symbol: str = "CASH"  # rows with this symbol are cash balances; quantity = amount
    exchange_aliases: dict[str, str] = field(default_factory=dict)  # e.g. {"TSX": "XTSE"}


@dataclass(frozen=True)
class ImportedHoldings:
    positions: dict[str, Decimal]
    cash: dict[str, Decimal]
    unknown_rows: list[str]
    source_file_sha256: str


def resolve(instruments: dict[str, Instrument], symbol: str, exchange: str) -> Instrument | None:
    for inst in instruments.values():
        if inst.symbol == symbol and inst.exchange == exchange:
            return inst
    return None


def read_holdings_csv(path: str | Path, instruments: dict[str, Instrument],
                      mapping: HoldingsMapping = HoldingsMapping()) -> ImportedHoldings:
    import hashlib

    raw = Path(path).read_bytes()
    text = raw.decode("utf-8-sig")
    positions: dict[str, Decimal] = {}
    cash: dict[str, Decimal] = {}
    unknown: list[str] = []
    reader = csv.DictReader(text.splitlines())
    missing = {mapping.symbol, mapping.quantity} - set(reader.fieldnames or [])
    if missing:
        raise ImportError_(f"export is missing mapped columns {sorted(missing)}; check your column mapping")
    for n, row in enumerate(reader, start=2):
        sym = (row.get(mapping.symbol) or "").strip()
        qty = to_decimal(row[mapping.quantity])
        if sym == mapping.cash_symbol:
            ccy = (row.get(mapping.currency) or "").strip()
            if not ccy:
                raise ImportError_(f"line {n}: cash row without currency")
            cash[ccy] = cash.get(ccy, ZERO) + qty
            continue
        exch = (row.get(mapping.exchange) or "").strip()
        exch = mapping.exchange_aliases.get(exch, exch)
        inst = resolve(instruments, sym, exch)
        if inst is None:
            unknown.append(f"line {n}: {sym}@{exch or '?'} not in instrument registry")
            continue
        if qty < ZERO:
            raise ImportError_(f"line {n}: negative quantity (short positions are not supported)")
        positions[inst.instrument_id] = positions.get(inst.instrument_id, ZERO) + qty
    return ImportedHoldings(positions, cash, unknown, hashlib.sha256(raw).hexdigest())


@dataclass(frozen=True)
class ActivityRow:
    """One row of a neutral activity export (see examples/activity.sample.csv)."""

    transaction_id: str
    trade_date: str
    settlement_date: str | None
    kind: str  # BUY, SELL, DIVIDEND, ROC, CONTRIBUTION, WITHDRAWAL, FEE, NCDIS, SPLIT, FX_CONVERSION
    instrument_id: str | None
    quantity: Decimal
    price: Decimal
    gross_amount: Decimal
    fees: Decimal
    currency: str
    fx_rate_to_cad: Decimal | None
    account_id: str


def read_activity_csv(path: str | Path, instruments: dict[str, Instrument]) -> list[ActivityRow]:
    out = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for n, row in enumerate(csv.DictReader(fh), start=2):
            iid = None
            if row.get("symbol"):
                inst = resolve(instruments, row["symbol"].strip(), row.get("exchange", "").strip())
                if inst is None:
                    raise ImportError_(f"line {n}: unknown instrument {row['symbol']}@{row.get('exchange')}")
                iid = inst.instrument_id
            out.append(ActivityRow(
                transaction_id=row["transaction_id"], trade_date=row["trade_date"],
                settlement_date=row.get("settlement_date") or None, kind=row["kind"].strip().upper(),
                instrument_id=iid, quantity=to_decimal(row.get("quantity") or "0"),
                price=to_decimal(row.get("price") or "0"), gross_amount=to_decimal(row.get("gross_amount") or "0"),
                fees=to_decimal(row.get("fees") or "0"), currency=row["currency"].strip(),
                fx_rate_to_cad=to_decimal(row["fx_rate_to_cad"]) if row.get("fx_rate_to_cad") else None,
                account_id=row["account_id"].strip(),
            ))
    return out


def parse_as_of(s: str) -> datetime:
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        raise ImportError_("export timestamp must include a timezone offset, e.g. 2026-10-23T16:00:00-04:00")
    return dt
