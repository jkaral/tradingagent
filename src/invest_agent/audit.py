"""Append-only audit log with a hash chain.

The chain lets ``verify_chain`` detect edits, deletions or re-ordering of rows
written by this application. It is NOT tamper-proof: anyone who can write the
database file can rebuild a consistent chain. Independent anchoring (e.g.
periodically recording the head hash somewhere you control) plus OS-level
access control is required for stronger guarantees.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime

from . import SOFTWARE_VERSION
from .db import iso
from .hashing import canonical_json, sha256_hex
from .schemas import AuditEvent


def _head(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT event_hash FROM audit_events ORDER BY seq DESC LIMIT 1").fetchone()
    return row[0] if row else None


def record(
    conn: sqlite3.Connection,
    *,
    actor: str,
    event_type: str,
    now: datetime,
    correlation_id: str | None = None,
    input_refs: tuple[str, ...] = (),
    output_refs: tuple[str, ...] = (),
    policy_version: str | None = None,
    reasons: tuple[str, ...] = (),
    payload: dict | None = None,
) -> AuditEvent:
    """Append an event. Call inside the caller's transaction so the audit row
    commits or rolls back together with the state change it describes."""
    ev = AuditEvent(
        event_id=str(uuid.uuid4()),
        correlation_id=correlation_id or str(uuid.uuid4()),
        actor=actor,
        event_type=event_type,
        occurred_at=now,
        input_refs=input_refs,
        output_refs=output_refs,
        policy_version=policy_version,
        software_version=SOFTWARE_VERSION,
        reasons=reasons,
        payload=payload or {},
        prev_hash=_head(conn),
    )
    body = canonical_json(ev)
    conn.execute(
        "INSERT INTO audit_events(event_id, correlation_id, actor, event_type, occurred_at,"
        " event_json, prev_hash, event_hash) VALUES (?,?,?,?,?,?,?,?)",
        (ev.event_id, ev.correlation_id, actor, event_type, iso(now), body, ev.prev_hash, sha256_hex(body)),
    )
    return ev


def verify_chain(conn: sqlite3.Connection) -> tuple[bool, str]:
    prev = None
    n = 0
    for row in conn.execute("SELECT seq, event_json, prev_hash, event_hash FROM audit_events ORDER BY seq"):
        n += 1
        if row["prev_hash"] != prev:
            return False, f"chain break at seq {row['seq']}: prev_hash mismatch"
        if sha256_hex(row["event_json"]) != row["event_hash"]:
            return False, f"content hash mismatch at seq {row['seq']}"
        prev = row["event_hash"]
    return True, f"{n} events verified; head={prev}"
