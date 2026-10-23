"""Reconciliation of a reported snapshot (broker export / paper broker) against
the internal book (last reconciled snapshot + recorded fills and cash entries).

Outcomes
* BASELINE   - no internal book yet; the report becomes the starting point
               (proposals then require review until a later reconciliation matches).
* RECONCILED - every position and cash balance matches within tolerance.
* MISMATCH   - anything differs, or unknown instruments were reported. Proposals
               and submissions are blocked until resolved (re-import, record the
               missing activity, or explicitly accept the report with an audit note).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from . import audit
from .db import iso, transaction
from .ledger import SnapshotInput, internal_book, save_snapshot
from .money import ZERO
from .orderstate import OPEN_STATES
from .schemas import ReconStatus

QTY_TOLERANCE = Decimal("0.000001")
CASH_TOLERANCE = Decimal("0.01")


@dataclass
class ReconResult:
    status: ReconStatus
    snapshot_id: str
    position_diffs: dict[str, tuple[Decimal, Decimal]] = field(default_factory=dict)  # iid -> (internal, reported)
    cash_diffs: dict[str, tuple[Decimal, Decimal]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def compare(internal_pos, internal_cash, reported_pos, reported_cash):
    pdiff, cdiff = {}, {}
    for k in sorted(set(internal_pos) | set(reported_pos)):
        a, b = internal_pos.get(k, ZERO), reported_pos.get(k, ZERO)
        if abs(a - b) > QTY_TOLERANCE:
            pdiff[k] = (a, b)
    for k in sorted(set(internal_cash) | set(reported_cash)):
        a, b = internal_cash.get(k, ZERO), reported_cash.get(k, ZERO)
        if abs(a - b) > CASH_TOLERANCE:
            cdiff[k] = (a, b)
    return pdiff, cdiff


def reconcile(conn: sqlite3.Connection, report: SnapshotInput, now: datetime, *,
              unknown_rows: list[str] = (), actor: str = "reconciler") -> ReconResult:
    with transaction(conn):
        book = internal_book(conn, report.account_id)
        notes = list(unknown_rows)
        if book is None:
            status = ReconStatus.BASELINE if not unknown_rows else ReconStatus.MISMATCH
            pdiff, cdiff = {}, {}
            notes.append("First snapshot: established as baseline.")
        else:
            internal_pos = {k: h.quantity for k, h in book.holdings.items()}
            pdiff, cdiff = compare(internal_pos, book.cash, report.positions, report.cash)
            status = ReconStatus.RECONCILED if not (pdiff or cdiff or unknown_rows) else ReconStatus.MISMATCH
            open_n = conn.execute(
                "SELECT COUNT(*) FROM orders WHERE account_id=? AND state IN (%s)" % ",".join("?" * len(OPEN_STATES)),
                (report.account_id, *[s.value for s in OPEN_STATES]),
            ).fetchone()[0]
            if open_n and status is ReconStatus.MISMATCH:
                notes.append(f"{open_n} open/unknown order(s) may explain differences; resolve them first.")
        sid = save_snapshot(conn, report, status, now)
        if status in (ReconStatus.RECONCILED, ReconStatus.BASELINE):
            conn.execute("UPDATE accounts SET last_reconciled_at=? WHERE account_id=?", (iso(now), report.account_id))
        audit.record(conn, actor=actor, event_type="RECONCILIATION", now=now, input_refs=(sid,),
                     reasons=tuple(notes[:20]),
                     payload={"status": status.value,
                              "position_diffs": {k: [str(a), str(b)] for k, (a, b) in pdiff.items()},
                              "cash_diffs": {k: [str(a), str(b)] for k, (a, b) in cdiff.items()}})
    return ReconResult(status, sid, pdiff, cdiff, notes)


def accept_snapshot(conn: sqlite3.Connection, snapshot_id: str, actor: str, note: str, now: datetime) -> None:
    """Explicit human override: treat a mismatched report as the new truth."""
    if not note.strip():
        raise ValueError("an explanatory note is required to accept a mismatched snapshot")
    with transaction(conn):
        conn.execute("UPDATE portfolio_snapshots SET recon_status='RECONCILED' WHERE snapshot_id=?", (snapshot_id,))
        audit.record(conn, actor=actor, event_type="SNAPSHOT_ACCEPTED_BY_USER", now=now, input_refs=(snapshot_id,),
                     reasons=(note,))
