"""Operational acquisition lots, used ONLY for the optional minimum-holding-period rule.

Matching convention (documented, operational): sales consume the oldest
remaining lot first. This is a portfolio-policy convenience. It is NOT
Canadian tax-lot accounting; ACB for identical properties is pooled and lives
in ``tax.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from .money import ZERO


@dataclass(frozen=True)
class OperationalLot:
    lot_id: str
    instrument_id: str
    acquired_on: date
    quantity: Decimal
    remaining: Decimal


def holding_days(acquired_on: date, sale_date: date) -> int:
    """Calendar days from acquisition trade date to sale trade date."""
    return (sale_date - acquired_on).days


def eligible_sell_quantity(
    lots: list[OperationalLot], instrument_id: str, sale_date: date, min_holding_days: int | None
) -> Decimal:
    rel = [lot for lot in lots if lot.instrument_id == instrument_id]
    if min_holding_days is None:
        return sum((lot.remaining for lot in rel), ZERO)
    return sum(
        (lot.remaining for lot in rel if holding_days(lot.acquired_on, sale_date) >= min_holding_days),
        ZERO,
    )


def consume(lots: list[OperationalLot], instrument_id: str, quantity: Decimal) -> list[OperationalLot]:
    """Consume ``quantity`` oldest-first. Raises if lots are insufficient."""
    out, need = [], quantity
    for lot in sorted(lots, key=lambda x: (x.acquired_on, x.lot_id)):
        if lot.instrument_id != instrument_id or need == ZERO or lot.remaining == ZERO:
            out.append(lot)
            continue
        take = min(lot.remaining, need)
        need -= take
        out.append(replace(lot, remaining=lot.remaining - take))
    if need > ZERO:
        raise ValueError(f"operational lots insufficient for {instrument_id}: short {need}")
    return out
