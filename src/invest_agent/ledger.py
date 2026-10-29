"""Operational ledger: snapshots, internal book, reservations, fill effects.

The *internal book* is the latest reconciled portfolio snapshot plus the
effects of fills recorded after it. Reservations for open orders are tracked
separately so capacity = book - active reservations.

Operational records only. Tax ACB is computed separately in ``tax.py``.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from .db import iso, parse_iso
from .hashing import content_hash
from .lots import OperationalLot
from .money import ZERO, to_decimal
from .portfolio import Holding, PortfolioState
from .schemas import CashEntryType, PositionSnapshot, ReconStatus, Side


@dataclass(frozen=True)
class SnapshotInput:
    account_id: str
    as_of: datetime
    source: str
    positions: dict[str, Decimal]
    cash: dict[str, Decimal]


def save_snapshot(conn: sqlite3.Connection, snap: SnapshotInput, recon_status: ReconStatus, now: datetime) -> str:
    sid = f"SNAP-{uuid.uuid4().hex[:12]}"
    body = {"positions": snap.positions, "cash": snap.cash, "as_of": snap.as_of, "source": snap.source}
    conn.execute(
        "INSERT INTO portfolio_snapshots(snapshot_id, account_id, as_of, source, cash_json, content_hash,"
        " recon_status, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (sid, snap.account_id, iso(snap.as_of), snap.source,
         json.dumps({k: str(v) for k, v in sorted(snap.cash.items())}),
         content_hash(body), recon_status.value, iso(now)),
    )
    for iid, qty in sorted(snap.positions.items()):
        ps = PositionSnapshot(snapshot_id=sid, account_id=snap.account_id, instrument_id=iid, quantity=qty,
                              source=snap.source if snap.source in ("USER_EXPORT", "PAPER_BROKER", "LEDGER_REPLAY", "SAMPLE") else "USER_EXPORT",
                              recon_status=recon_status)
        conn.execute(
            "INSERT INTO position_snapshots(snapshot_id, instrument_id, quantity, position_json) VALUES (?,?,?,?)",
            (sid, iid, str(qty), ps.model_dump_json()),
        )
    return sid


def latest_snapshot(conn: sqlite3.Connection, account_id: str, *, reconciled_only: bool = True):
    q = "SELECT * FROM portfolio_snapshots WHERE account_id=?"
    if reconciled_only:
        q += " AND recon_status IN ('RECONCILED','BASELINE')"
    row = conn.execute(q + " ORDER BY as_of DESC, created_at DESC LIMIT 1", (account_id,)).fetchone()
    if row is None:
        return None
    positions = {
        r["instrument_id"]: to_decimal(r["quantity"])
        for r in conn.execute("SELECT instrument_id, quantity FROM position_snapshots WHERE snapshot_id=?",
                              (row["snapshot_id"],))
    }
    cash = {k: to_decimal(v) for k, v in json.loads(row["cash_json"]).items()}
    return row, positions, cash


def active_reservations(conn: sqlite3.Connection, account_id: str) -> tuple[dict[str, Decimal], dict[str, Decimal]]:
    cash: dict[str, Decimal] = {}
    qty: dict[str, Decimal] = {}
    for r in conn.execute("SELECT kind, currency, instrument_id, amount FROM reservations WHERE account_id=? AND active=1",
                          (account_id,)):
        amt = to_decimal(r["amount"])
        if r["kind"] == "CASH":
            cash[r["currency"]] = cash.get(r["currency"], ZERO) + amt
        else:
            qty[r["instrument_id"]] = qty.get(r["instrument_id"], ZERO) + amt
    return cash, qty


def internal_book(conn: sqlite3.Connection, account_id: str) -> PortfolioState | None:
    snap = latest_snapshot(conn, account_id)
    if snap is None:
        return None
    row, positions, cash = snap
    as_of = parse_iso(row["as_of"])
    positions, cash = dict(positions), dict(cash)
    for e in conn.execute(
        "SELECT currency, amount FROM cash_ledger WHERE account_id=? AND book_snapshot_id=?",
        (account_id, row["snapshot_id"]),
    ):
        cash[e["currency"]] = cash.get(e["currency"], ZERO) + to_decimal(e["amount"])
    for f in conn.execute(
        "SELECT o.instrument_id, o.side, f.quantity FROM fills f JOIN orders o ON o.order_id=f.order_id "
        "WHERE o.account_id=? AND f.book_snapshot_id=?",
        (account_id, row["snapshot_id"]),
    ):
        q = to_decimal(f["quantity"])
        positions[f["instrument_id"]] = positions.get(f["instrument_id"], ZERO) + (q if f["side"] == "BUY" else -q)
    res_cash, res_qty = active_reservations(conn, account_id)
    # Cash earmarked for tax (tax_reserve.py) is unavailable to strategies.
    from .tax_reserve import current_reserve

    tax_held = current_reserve(conn, account_id)
    if tax_held > ZERO:
        res_cash["CAD"] = res_cash.get("CAD", ZERO) + tax_held
    holdings = {
        iid: Holding(iid, q, min(res_qty.get(iid, ZERO), q)) for iid, q in positions.items() if q != ZERO
    }
    return PortfolioState(account_id=account_id, snapshot_id=row["snapshot_id"], as_of=as_of,
                          holdings=holdings, cash=cash, reserved_cash=res_cash)


def load_lots(conn: sqlite3.Connection, account_id: str) -> list[OperationalLot]:
    return [
        OperationalLot(r["lot_id"], r["instrument_id"], date.fromisoformat(r["acquired_on"]),
                       to_decimal(r["quantity"]), to_decimal(r["remaining"]))
        for r in conn.execute("SELECT * FROM operational_lots WHERE account_id=? ORDER BY acquired_on, lot_id", (account_id,))
    ]


def add_lot(conn, account_id: str, instrument_id: str, acquired_on: date, qty: Decimal, source_ref: str) -> None:
    conn.execute(
        "INSERT INTO operational_lots(lot_id, account_id, instrument_id, acquired_on, quantity, remaining, source_ref)"
        " VALUES (?,?,?,?,?,?,?)",
        (f"LOT-{uuid.uuid4().hex[:12]}", account_id, instrument_id, acquired_on.isoformat(), str(qty), str(qty), source_ref),
    )


def consume_lots(conn, account_id: str, instrument_id: str, qty: Decimal) -> Decimal:
    """Consume oldest-first; returns any quantity not covered by recorded lots
    (e.g. holdings imported without acquisition dates)."""
    need = qty
    for r in conn.execute(
        "SELECT lot_id, remaining FROM operational_lots WHERE account_id=? AND instrument_id=? "
        "AND CAST(remaining AS REAL) > 0 ORDER BY acquired_on, lot_id", (account_id, instrument_id)
    ).fetchall():
        if need == ZERO:
            break
        rem = to_decimal(r["remaining"])
        take = min(rem, need)
        conn.execute("UPDATE operational_lots SET remaining=? WHERE lot_id=?", (str(rem - take), r["lot_id"]))
        need -= take
    return need


def add_cash_entry(conn, *, account_id: str, currency: str, amount: Decimal, entry_type: CashEntryType,
                   trade_date: date | None, source_transaction_id: str, now: datetime,
                   settlement_date: date | None = None, recon: ReconStatus = ReconStatus.UNRECONCILED,
                   book_snapshot_id: str | None = None) -> None:
    conn.execute(
        "INSERT INTO cash_ledger(entry_id, account_id, currency, amount, entry_type, trade_date, settlement_date,"
        " source_transaction_id, recon_status, book_snapshot_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (f"CL-{uuid.uuid4().hex[:12]}", account_id, currency, str(amount), entry_type.value,
         trade_date.isoformat() if trade_date else None,
         settlement_date.isoformat() if settlement_date else None, source_transaction_id, recon.value,
         book_snapshot_id, iso(now)),
    )


def fill_cash_effect(side: Side, qty: Decimal, price: Decimal, fees: Decimal) -> Decimal:
    return -(qty * price) - fees if side is Side.BUY else qty * price - fees
