"""Builds policy-check contexts from persisted state.

Shared by the review (proposal generation) and execution (pre-submission
revalidation) so both apply identical rules to identical data.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta
from decimal import Decimal

from .broker.base import Capability, CapabilityStatus
from .db import get_state, parse_iso
from .ledger import latest_snapshot
from .money import ZERO, to_decimal
from .performance import current_drawdown, twr_index
from .policy import AccountContext, ActivityRecord
from .schemas import AccountProfile, InvestmentPolicy, ReconStatus, Side

KILL_SWITCH_KEY = "kill_switch"
PAUSED_KEY = "paused_reason"
ACTIVE_POLICY_KEY = "active_policy_version"
ACTIVE_POLICY_HASH_KEY = "active_policy_hash"


def recon_status(conn: sqlite3.Connection, account_id: str) -> ReconStatus:
    row = conn.execute(
        "SELECT recon_status FROM portfolio_snapshots WHERE account_id=? ORDER BY as_of DESC, created_at DESC LIMIT 1",
        (account_id,),
    ).fetchone()
    return ReconStatus(row[0]) if row else ReconStatus.UNRECONCILED


def kill_switch_on(conn: sqlite3.Connection) -> bool:
    return get_state(conn, KILL_SWITCH_KEY, "off") == "on"


def drawdown(conn: sqlite3.Connection, account_id: str) -> Decimal | None:
    rows = conn.execute(
        "SELECT total_base, external_flow_base FROM valuation_history WHERE account_id=? ORDER BY as_of", (account_id,)
    ).fetchall()
    if len(rows) < 2:
        return None
    idx = twr_index([to_decimal(r[0]) for r in rows], [to_decimal(r[1]) for r in rows])
    return to_decimal(f"{current_drawdown(idx):.6f}")


def mean_value(conn: sqlite3.Connection, account_id: str, window_days: int, now: datetime,
               fallback: Decimal | None) -> Decimal | None:
    start = (now - timedelta(days=window_days)).isoformat()
    vals = [to_decimal(r[0]) for r in conn.execute(
        "SELECT total_base FROM valuation_history WHERE account_id=? AND as_of >= ?", (account_id, start))]
    if not vals:
        return fallback
    return sum(vals, ZERO) / len(vals)


def recent_activity(conn: sqlite3.Connection, account_id: str, since: date) -> list[ActivityRecord]:
    """Orders that count toward rolling limits: anything sent or possibly sent
    (incl. open, partially filled, unknown, frozen) and anything that filled."""
    out = []
    for r in conn.execute(
        "SELECT created_at, side, est_notional_base, state, filled_quantity FROM orders WHERE account_id=?",
        (account_id,),
    ):
        d = parse_iso(r["created_at"]).date()
        if d < since:
            continue
        if r["state"] == "REJECTED" and to_decimal(r["filled_quantity"]) == ZERO:
            continue
        out.append(ActivityRecord(trade_date=d, side=Side(r["side"]),
                                  notional_base=to_decimal(r["est_notional_base"])))
    return out


def build_account_context(
    conn: sqlite3.Connection,
    account: AccountProfile,
    policy: InvestmentPolicy,
    now: datetime,
    broker_caps: dict[Capability, CapabilityStatus] | None = None,
) -> AccountContext:
    return AccountContext(
        account=account,
        policy=policy,
        active_policy_version=get_state(conn, ACTIVE_POLICY_KEY, "") or "",
        active_policy_hash=get_state(conn, ACTIVE_POLICY_HASH_KEY, "") or "",
        recon_status=recon_status(conn, account.account_id),
        kill_switch=kill_switch_on(conn),
        paused_reason=get_state(conn, PAUSED_KEY) or None,
        now=now,
        drawdown=drawdown(conn, account.account_id),
        broker_capabilities=broker_caps or {},
    )


def has_snapshot(conn: sqlite3.Connection, account_id: str) -> bool:
    return latest_snapshot(conn, account_id) is not None
