"""Scheduled review: evaluate -> propose (or explicit no-action) -> persist.

Idempotency: one active review run per (account, review period). Re-running
the same period returns the stored run instead of producing duplicate
proposals. After a missed review, the next run covers the *current* period
only; missed periods are never back-filled with trades.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import audit
from .approvals import expire_stale, store_proposal
from .context import build_account_context, mean_value, recent_activity
from .costs import CostModel
from .db import iso, transaction
from .ledger import internal_book, load_lots
from .marketdata import PriceBook
from .money import ZERO
from .policy import ProposalContext, evaluate
from .portfolio import value_portfolio
from .schemas import AccountProfile, Instrument, InvestmentPolicy, Outcome, TradeProposal
from .strategy import STRATEGY_NAME, plan


def review_key(now: datetime, schedule: str) -> str:
    if schedule == "QUARTERLY":
        return f"{now.year}-Q{(now.month - 1) // 3 + 1}"
    return f"{now.year}-{now.month:02d}"


@dataclass
class ReviewResult:
    review_run_id: str
    review_key: str
    reused: bool
    outcome: str
    account_decision: dict
    proposals: list[TradeProposal] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    valuation: dict = field(default_factory=dict)


def _existing(conn: sqlite3.Connection, account_id: str, key: str):
    return conn.execute(
        "SELECT * FROM review_runs WHERE account_id=? AND review_key=? AND superseded_by IS NULL", (account_id, key)
    ).fetchone()


def _load_proposals(conn, run_id: str) -> list[TradeProposal]:
    return [TradeProposal.model_validate_json(r[0]) for r in
            conn.execute("SELECT proposal_json FROM proposals WHERE review_run_id=? ORDER BY proposal_id", (run_id,))]


def run_review(
    conn: sqlite3.Connection,
    *,
    account: AccountProfile,
    policy: InvestmentPolicy,
    instruments: dict[str, Instrument],
    prices: PriceBook,
    costs: CostModel,
    now: datetime,
    actor: str = "scheduler",
    force_new_run: bool = False,
) -> ReviewResult:
    key = review_key(now, policy.review_schedule)
    with transaction(conn):
        expire_stale(conn, now)
        prior = _existing(conn, account.account_id, key)
        if prior is not None and not force_new_run:
            res = json.loads(prior["result_json"])
            return ReviewResult(prior["review_run_id"], key, True, prior["outcome"], res["account_decision"],
                                _load_proposals(conn, prior["review_run_id"]), res["notes"], res["valuation"])
        run_id = f"REV-{uuid.uuid4().hex[:12]}"
        if prior is not None:
            conn.execute("UPDATE review_runs SET superseded_by=? WHERE review_run_id=?", (run_id, prior["review_run_id"]))
            conn.execute("UPDATE proposals SET status='SUPERSEDED' WHERE review_run_id=? AND status='OPEN'",
                         (prior["review_run_id"],))

        actx = build_account_context(conn, account, policy, now)
        acct_decision = evaluate(actx)
        book = internal_book(conn, account.account_id)
        notes: list[str] = []
        proposals: list[TradeProposal] = []
        valuation_summary: dict = {}
        outcome = "NO_ACTION"
        if book is None:
            notes.append("NO_RECONCILED_SNAPSHOT: import a holdings export first")
            outcome = "BLOCKED"
        elif acct_decision.outcome is Outcome.BLOCK:
            notes.append("ACCOUNT_LEVEL_BLOCK: no proposals generated: " + ",".join(acct_decision.reasons))
            outcome = "BLOCKED"
        else:
            val = value_portfolio(book, instruments, prices, account.base_currency, now)
            valuation_summary = {
                "valid": val.valid, "total": str(val.total), "cash_base": str(val.cash_base),
                "weights": {k: str(v) for k, v in val.weights.items()}, "cash_weight": str(val.cash_weight),
                "deviations": {k: str(v) for k, v in val.deviation(policy.targets).items()},
                "problems": list(val.problems),
            }
            if val.valid:
                conn.execute(
                    "INSERT OR IGNORE INTO valuation_history(account_id, as_of, total_base, external_flow_base, source)"
                    " VALUES (?,?,?,?,?)", (account.account_id, iso(now), str(val.total), "0", "REVIEW"))
            lots = load_lots(conn, account.account_id)
            sr = plan(state=book, valuation=val, instruments=instruments, policy=policy, prices=prices,
                      lots=lots, costs=costs, decision_time=now)
            notes.extend(sr.notes)
            if sr.no_action_reason:
                notes.append(sr.no_action_reason)
            windows = [lim.window_days for lim in policy.rolling_limits] or [1]
            activity = recent_activity(conn, account.account_id, (now - timedelta(days=max(windows))).date())
            mean_v = mean_value(conn, account.account_id, 366, now, val.total if val.valid else None)
            reserve = max(policy.cash_reserve_min, policy.cash_target * val.total) if val.valid else policy.cash_reserve_min
            committed_cash = ZERO
            for tr in sr.trades:
                h = book.holdings.get(tr.instrument_id)
                pctx = ProposalContext(
                    instrument=instruments.get(tr.instrument_id), side=tr.side, quantity=tr.quantity,
                    order_type=tr.order_type, limit_price=tr.limit_price, est_notional_base=tr.est_notional_base,
                    # earlier buys in this same review consume capacity too
                    available_cash_base=book.available_cash(account.base_currency) - committed_cash,
                    cash_reserve_required=reserve,
                    available_quantity=h.available_quantity if h else ZERO, lots=lots,
                    post_trade_weight=sr.post_trade_weights.get(tr.instrument_id, ZERO),
                    recent_activity=activity, mean_portfolio_value_base=mean_v, prices=prices,
                    base_currency=account.base_currency,
                )
                decision = evaluate(actx, pctx)
                if tr.side.value == "BUY":
                    committed_cash += tr.est_notional_base
                p = TradeProposal(
                    proposal_id=f"PRP-{uuid.uuid4().hex[:12]}", account_id=account.account_id, review_run_id=run_id,
                    portfolio_snapshot_id=book.snapshot_id, policy_version=policy.version,
                    policy_hash=policy.content_hash, instrument_id=tr.instrument_id, side=tr.side,
                    quantity=tr.quantity, currency=tr.currency, order_type=tr.order_type,
                    limit_price=tr.limit_price, reference_price=tr.reference_price,
                    reference_price_at=tr.reference_price_at, est_notional=tr.est_notional, est_fees=tr.est_fees,
                    est_fx_cost_base=tr.est_fx_cost_base, est_notional_base=tr.est_notional_base,
                    weight_before=val.weights.get(tr.instrument_id, ZERO),
                    weight_after_est=min(sr.post_trade_weights.get(tr.instrument_id, ZERO), 1),
                    strategy=STRATEGY_NAME, reason=tr.reason, decision=decision, created_at=now,
                    expires_at=now + timedelta(hours=float(policy.proposal_ttl_hours)),
                )
                proposals.append(p)
            outcome = "PROPOSALS" if proposals else "NO_ACTION"
        result = {
            "account_decision": json.loads(acct_decision.model_dump_json()),
            "notes": notes,
            "valuation": valuation_summary,
        }
        conn.execute(
            "INSERT INTO review_runs(review_run_id, account_id, review_key, snapshot_id, policy_version, outcome,"
            " result_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (run_id, account.account_id, key, book.snapshot_id if book else "-", policy.version, outcome,
             json.dumps(result), iso(now)),
        )
        for p in proposals:
            store_proposal(conn, p)
        audit.record(conn, actor=actor, event_type="REVIEW_COMPLETED", now=now, correlation_id=run_id,
                     input_refs=(book.snapshot_id if book else "-",),
                     output_refs=tuple(p.proposal_id for p in proposals), policy_version=policy.version,
                     reasons=tuple(notes[:20]), payload={"outcome": outcome, "review_key": key})
    return ReviewResult(run_id, key, False, outcome, result["account_decision"], proposals, notes, valuation_summary)
