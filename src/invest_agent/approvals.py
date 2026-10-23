"""Proposal storage and the approval workflow.

An approval binds to the proposal's immutable content hash and to the policy
version. Any material change to the proposal (new hash) or to the policy
(new version) invalidates it; approvals also expire and can be revoked.
An approval can only be created by a human actor through the CLI; the
research component has no access to this module's write functions.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

from . import audit
from .db import iso, parse_iso, transaction
from .schemas import Approval, InvestmentPolicy, Outcome, TradeProposal


APPROVAL_NOTIONAL_HEADROOM = Decimal("1.005")


class ApprovalError(RuntimeError):
    pass


def store_proposal(conn: sqlite3.Connection, p: TradeProposal) -> None:
    conn.execute(
        "INSERT INTO proposals(proposal_id, review_run_id, account_id, content_hash, proposal_json, outcome, status,"
        " created_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (p.proposal_id, p.review_run_id, p.account_id, p.content_hash, p.model_dump_json(),
         p.decision.outcome.value, "OPEN", iso(p.created_at), iso(p.expires_at)),
    )


def load_proposal(conn: sqlite3.Connection, proposal_id: str) -> tuple[TradeProposal, str, str]:
    row = conn.execute("SELECT proposal_json, content_hash, status FROM proposals WHERE proposal_id=?",
                       (proposal_id,)).fetchone()
    if row is None:
        raise ApprovalError(f"unknown proposal {proposal_id}")
    p = TradeProposal.model_validate_json(row["proposal_json"])
    if p.content_hash != row["content_hash"]:
        raise ApprovalError(f"stored proposal {proposal_id} content does not match its hash")
    return p, row["content_hash"], row["status"]


def approve(
    conn: sqlite3.Connection,
    *,
    proposal_id: str,
    expected_hash: str,
    approver: str,
    policy: InvestmentPolicy,
    now: datetime,
    max_quantity: Decimal | None = None,
    limit_price_bound: Decimal | None = None,
    ttl_hours: Decimal | None = None,
) -> Approval:
    """The approver must quote the hash they reviewed; a mismatch is refused."""
    with transaction(conn):
        p, stored_hash, status = load_proposal(conn, proposal_id)
        if expected_hash != stored_hash:
            raise ApprovalError("hash you reviewed does not match the stored proposal")
        if status != "OPEN":
            raise ApprovalError(f"proposal status is {status}, not OPEN")
        if p.decision.outcome is Outcome.BLOCK:
            raise ApprovalError("blocked proposals cannot be approved: " + ",".join(p.decision.reasons))
        if p.policy_version != policy.version or p.policy_hash != policy.content_hash:
            raise ApprovalError("proposal was generated under a different policy; rerun the review")
        if now >= p.expires_at:
            raise ApprovalError("proposal has expired")
        ttl = ttl_hours if ttl_hours is not None else policy.approval_ttl_hours
        expires = min(now + timedelta(hours=float(ttl)), p.expires_at)
        qty = max_quantity if max_quantity is not None else p.quantity
        if qty > p.quantity:
            raise ApprovalError("approved quantity cannot exceed proposed quantity")
        bound = limit_price_bound if limit_price_bound is not None else p.limit_price
        a = Approval(
            approval_id=f"APR-{uuid.uuid4().hex[:12]}", proposal_id=proposal_id, proposal_hash=stored_hash,
            policy_version=policy.version, approved_by=approver, approved_at=now, expires_at=expires,
            max_quantity=qty, limit_price_bound=bound,
            # 50 bps headroom absorbs FX drift between approval and submission for
            # non-base instruments; quantity and limit price bounds stay exact.
            max_notional=p.est_notional_base * APPROVAL_NOTIONAL_HEADROOM,
        )
        conn.execute(
            "INSERT INTO approvals(approval_id, proposal_id, proposal_hash, policy_version, approval_json,"
            " approved_at, expires_at) VALUES (?,?,?,?,?,?,?)",
            (a.approval_id, proposal_id, stored_hash, policy.version, a.model_dump_json(), iso(now), iso(expires)),
        )
        conn.execute("UPDATE proposals SET status='APPROVED' WHERE proposal_id=?", (proposal_id,))
        audit.record(conn, actor=f"user:{approver}", event_type="PROPOSAL_APPROVED", now=now,
                     correlation_id=p.review_run_id, input_refs=(proposal_id, stored_hash),
                     output_refs=(a.approval_id,), policy_version=policy.version)
    return a


def revoke(conn: sqlite3.Connection, approval_id: str, actor: str, now: datetime) -> None:
    with transaction(conn):
        row = conn.execute("SELECT approval_json, proposal_id, revoked_at FROM approvals WHERE approval_id=?",
                           (approval_id,)).fetchone()
        if row is None:
            raise ApprovalError(f"unknown approval {approval_id}")
        if row["revoked_at"]:
            return
        a = Approval.model_validate_json(row["approval_json"]).model_copy(update={"revoked_at": now})
        conn.execute("UPDATE approvals SET revoked_at=?, approval_json=? WHERE approval_id=?",
                     (iso(now), a.model_dump_json(), approval_id))
        conn.execute("UPDATE proposals SET status='OPEN' WHERE proposal_id=? AND status='APPROVED'",
                     (row["proposal_id"],))
        audit.record(conn, actor=actor, event_type="APPROVAL_REVOKED", now=now, input_refs=(approval_id,))


def latest_approval(conn: sqlite3.Connection, proposal_id: str) -> Approval | None:
    row = conn.execute(
        "SELECT approval_json FROM approvals WHERE proposal_id=? AND approval_id NOT LIKE 'APR-NONE-%' "
        "ORDER BY approved_at DESC LIMIT 1", (proposal_id,)
    ).fetchone()
    return Approval.model_validate_json(row["approval_json"]) if row else None


def expire_stale(conn: sqlite3.Connection, now: datetime) -> int:
    n = 0
    for r in conn.execute("SELECT proposal_id, expires_at FROM proposals WHERE status IN ('OPEN','APPROVED')").fetchall():
        if parse_iso(r["expires_at"]) <= now:
            conn.execute("UPDATE proposals SET status='EXPIRED' WHERE proposal_id=?", (r["proposal_id"],))
            n += 1
    return n
