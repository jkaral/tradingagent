"""Execution service: approved proposal -> broker order, with recovery.

Guarantees (and non-guarantees)
-------------------------------
* A durable order row, its reservations and an outbox row are committed in
  ONE transaction before anything is sent. A crash after that commit leaves
  an outbox row that recovery treats as "possibly sent".
* The client order id is derived from the proposal hash, so one proposal can
  produce at most one order row (UNIQUE constraint) and a retry reuses the id.
* After a timeout we never blindly resend. We look the order up by client id;
  we only resend if the broker confirms the order is absent AND documents
  de-duplication by client id. Otherwise the order is frozen for review.
* Exactly-once execution across an unreliable network is NOT promised. These
  rules aim for at-most-once submission with explicit human review of
  ambiguous cases.
* The kill switch blocks new submissions immediately (checked inside the
  reservation transaction and again just before sending). Orders already at
  the broker stay live until a cancel is CONFIRMED by the broker.
* Live mode is unreachable unless the broker reports SUBMIT_ORDER as
  SUPPORTED_AUTHORIZED and live-activation checks pass; the paper broker
  reports SIMULATED and is only accepted in PAPER mode.
"""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from . import audit
from .approvals import latest_approval, load_proposal
from .broker.base import (
    BrokerAdapter,
    BrokerCapabilityError,
    BrokerFill,
    BrokerOrderRequest,
    BrokerOrderStatus,
    BrokerRejected,
    BrokerTimeout,
    Capability,
    CapabilityStatus,
)
from .context import build_account_context, kill_switch_on, mean_value, recent_activity
from .costs import BPS, CostModel
from .db import get_state, iso, set_state, transaction
from .ledger import (
    active_reservations,
    add_cash_entry,
    add_lot,
    consume_lots,
    fill_cash_effect,
    internal_book,
    load_lots,
)
from .marketdata import PriceBook
from .money import ZERO, to_decimal
from .orderstate import OPEN_STATES, check
from .policy import ProposalContext, evaluate
from .portfolio import value_portfolio
from .schemas import (
    AccountProfile,
    CashEntryType,
    Instrument,
    InvestmentPolicy,
    OperationalMode,
    OrderState,
    Outcome,
    PolicyDecision,
    Side,
)

LOCK_LEASE = timedelta(minutes=5)
MAX_SUBMIT_ATTEMPTS = 2


class LockBusy(RuntimeError):
    pass


class ExecutionBlocked(RuntimeError):
    def __init__(self, decision: PolicyDecision | None, message: str):
        super().__init__(message)
        self.decision = decision


def acknowledged_by_approval(current: PolicyDecision, at_proposal: PolicyDecision) -> bool:
    """ALLOW passes. REVIEW_REQUIRED passes only if every review reason was
    already shown on the proposal the user approved. BLOCK never passes."""
    if current.outcome is Outcome.ALLOW:
        return True
    if current.outcome is Outcome.BLOCK:
        return False
    seen = {c.code for c in at_proposal.checks if c.outcome is Outcome.REVIEW_REQUIRED}
    return all(c.code in seen for c in current.checks if c.outcome is Outcome.REVIEW_REQUIRED)


@dataclass(frozen=True)
class SubmitResult:
    order_id: str | None
    state: OrderState | None
    decision: PolicyDecision | None
    message: str


class ExecutionService:
    def __init__(
        self,
        conn: sqlite3.Connection,
        broker: BrokerAdapter,
        account: AccountProfile,
        policy: InvestmentPolicy,
        instruments: dict[str, Instrument],
        prices: PriceBook,
        costs: CostModel,
        clock: Callable[[], datetime],
        worker_id: str | None = None,
    ):
        self.conn = conn
        self.broker = broker
        self.account = account
        self.policy = policy
        self.instruments = instruments
        self.prices = prices
        self.costs = costs
        self.clock = clock
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"

    # ------------------------------------------------------------------ locks
    def _acquire_lock(self, now: datetime) -> None:
        row = self.conn.execute("SELECT owner, lease_expires_at FROM execution_locks WHERE account_id=?",
                                (self.account.account_id,)).fetchone()
        if row and row["owner"] != self.worker_id and row["lease_expires_at"] > iso(now):
            raise LockBusy(f"account locked by {row['owner']} until {row['lease_expires_at']}")
        self.conn.execute(
            "INSERT INTO execution_locks(account_id, owner, acquired_at, lease_expires_at) VALUES (?,?,?,?) "
            "ON CONFLICT(account_id) DO UPDATE SET owner=excluded.owner, acquired_at=excluded.acquired_at, "
            "lease_expires_at=excluded.lease_expires_at",
            (self.account.account_id, self.worker_id, iso(now), iso(now + LOCK_LEASE)),
        )

    def _release_lock(self) -> None:
        self.conn.execute("DELETE FROM execution_locks WHERE account_id=? AND owner=?",
                          (self.account.account_id, self.worker_id))

    # ------------------------------------------------------------ transitions
    def _transition(self, order_id: str, to: OrderState, reason: str, now: datetime, **fields) -> None:
        row = self.conn.execute("SELECT state FROM orders WHERE order_id=?", (order_id,)).fetchone()
        frm = OrderState(row["state"])
        check(frm, to)
        sets = ", ".join(f"{k}=?" for k in fields)
        self.conn.execute(
            f"UPDATE orders SET state=?, updated_at=?{', ' + sets if sets else ''} WHERE order_id=?",
            (to.value, iso(now), *fields.values(), order_id),
        )
        self.conn.execute("INSERT INTO order_transitions(order_id, from_state, to_state, reason, at) VALUES (?,?,?,?,?)",
                          (order_id, frm.value, to.value, reason, iso(now)))
        audit.record(self.conn, actor=self.worker_id, event_type="ORDER_TRANSITION", now=now,
                     input_refs=(order_id,), reasons=(reason,), policy_version=self.policy.version,
                     payload={"from": frm.value, "to": to.value})

    # ----------------------------------------------------------- mode guard
    def _mode_guard(self) -> None:
        submit = self.broker.capabilities().get(Capability.SUBMIT_ORDER, CapabilityStatus.UNSUPPORTED)
        mode = self.account.mode
        if mode is OperationalMode.PAPER and submit is CapabilityStatus.SIMULATED:
            return
        if mode is OperationalMode.LIVE and submit is CapabilityStatus.SUPPORTED_AUTHORIZED:
            return  # live_activation_checks still run inside evaluate()
        raise ExecutionBlocked(None, f"mode {mode.value} cannot submit via {self.broker.name} ({submit.value})")

    # ------------------------------------------------------------- submission
    def _revalidate(self, proposal, approval, now: datetime) -> PolicyDecision:
        actx = build_account_context(self.conn, self.account, self.policy, now, self.broker.capabilities())
        book = internal_book(self.conn, self.account.account_id)
        inst = self.instruments.get(proposal.instrument_id)
        base = self.account.base_currency
        fx = self.prices.fx_rate(proposal.currency, base, now)
        price = proposal.limit_price or proposal.reference_price
        if fx is None or book is None or inst is None:
            notional_base = proposal.est_notional_base
        else:
            gross = proposal.quantity * price * fx
            fees = self.costs.commission(proposal.currency) * fx
            fxc = self.costs.fx_cost(gross, proposal.currency, base)
            notional_base = gross + fees + fxc if proposal.side is Side.BUY else gross - fees - fxc
        cash_avail = ZERO
        qty_avail = ZERO
        V = None
        reserve = self.policy.cash_reserve_min
        if book is not None:
            # cash in base currency only; non-base cash is not auto-deployed
            cash_avail = book.available_cash(base)
            h = book.holdings.get(proposal.instrument_id)
            qty_avail = h.available_quantity if h else ZERO
            val = value_portfolio(book, self.instruments, self.prices, base, now)
            if val.valid:
                V = val.total
                reserve = max(reserve, self.policy.cash_target * V)
        mean_v = mean_value(self.conn, self.account.account_id, 366, now, V)
        windows = [lim.window_days for lim in self.policy.rolling_limits] or [1]
        since = (now - timedelta(days=max(windows))).date()
        pctx = ProposalContext(
            instrument=inst, side=proposal.side, quantity=proposal.quantity, order_type=proposal.order_type,
            limit_price=proposal.limit_price, est_notional_base=notional_base,
            available_cash_base=cash_avail,
            cash_reserve_required=reserve,
            available_quantity=qty_avail, lots=load_lots(self.conn, self.account.account_id),
            post_trade_weight=proposal.weight_after_est,
            recent_activity=recent_activity(self.conn, self.account.account_id, since),
            mean_portfolio_value_base=mean_v, prices=self.prices, base_currency=base,
            approval=approval, proposal_hash=proposal.content_hash,
            proposal_policy_version=proposal.policy_version, proposal_expires_at=proposal.expires_at,
            require_approval=True,
        )
        return evaluate(actx, pctx, for_live_submission=self.account.mode is OperationalMode.LIVE)

    def submit(self, proposal_id: str) -> SubmitResult:
        self._mode_guard()
        now = self.clock()
        # ---- Phase A: validate + durable intent, atomically -----------------
        with transaction(self.conn):
            self._acquire_lock(now)
            existing = self.conn.execute("SELECT order_id, state FROM orders WHERE proposal_id=?",
                                         (proposal_id,)).fetchone()
            if existing:
                return SubmitResult(existing["order_id"], OrderState(existing["state"]), None,
                                    "order already exists for this proposal; not resubmitted")
            proposal, stored_hash, status = load_proposal(self.conn, proposal_id)
            approval = latest_approval(self.conn, proposal_id)
            decision = self._revalidate(proposal, approval, now)
            if status != "APPROVED" or not acknowledged_by_approval(decision, proposal.decision):
                audit.record(self.conn, actor=self.worker_id, event_type="SUBMISSION_BLOCKED", now=now,
                             input_refs=(proposal_id,), reasons=tuple(decision.reasons) or (f"status={status}",),
                             policy_version=self.policy.version)
                self._release_lock()
                return SubmitResult(None, None, decision, f"not submitted: status={status}, outcome={decision.outcome}")
            order_id = f"ORD-{uuid.uuid4().hex[:12]}"
            client_id = f"IA-{stored_hash[:24]}"
            notional_base = proposal.est_notional_base
            check(None, OrderState.SUBMITTING)
            self.conn.execute(
                "INSERT INTO orders(order_id, client_order_id, proposal_id, approval_id, account_id, instrument_id,"
                " side, order_type, quantity, limit_price, est_notional_base, state, broker, submit_attempts,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (order_id, client_id, proposal_id, approval.approval_id, self.account.account_id,
                 proposal.instrument_id, proposal.side.value, proposal.order_type.value, str(proposal.quantity),
                 None if proposal.limit_price is None else str(proposal.limit_price), str(notional_base),
                 OrderState.SUBMITTING.value, self.broker.name, 1, iso(now), iso(now)),
            )
            self.conn.execute("INSERT INTO order_transitions(order_id, from_state, to_state, reason, at) VALUES (?,?,?,?,?)",
                              (order_id, None, OrderState.SUBMITTING.value, "approved and revalidated", iso(now)))
            if proposal.side is Side.BUY:
                self._reserve(order_id, "CASH", self.account.base_currency, None, notional_base, now)
            else:
                self._reserve(order_id, "QUANTITY", None, proposal.instrument_id, proposal.quantity, now)
            self.conn.execute("INSERT INTO outbox(order_id, status, created_at, updated_at) VALUES (?,?,?,?)",
                              (order_id, "PENDING", iso(now), iso(now)))
            self.conn.execute("UPDATE proposals SET status='EXECUTED' WHERE proposal_id=?", (proposal_id,))
            audit.record(self.conn, actor=self.worker_id, event_type="ORDER_INTENT_RECORDED", now=now,
                         input_refs=(proposal_id, approval.approval_id), output_refs=(order_id, client_id),
                         policy_version=self.policy.version, reasons=tuple(c.code for c in decision.checks))
        # ---- Phase B: send ----------------------------------------------------
        try:
            return self._send(order_id)
        finally:
            with transaction(self.conn):
                self._release_lock()

    def record_manual_execution(self, proposal_id: str, *, quantity: Decimal, price: Decimal, fees: Decimal,
                                filled_at: datetime, actor: str, complete: bool = True) -> SubmitResult:
        """MANUAL mode: record an order the USER entered at the broker themselves.

        This records facts; it is not an execution path. Deviations from the
        approved proposal (no valid approval, more quantity, worse price) are
        recorded as policy exceptions in the audit log, not silently accepted.
        """
        now = self.clock()
        with transaction(self.conn):
            proposal, stored_hash, status = load_proposal(self.conn, proposal_id)
            approval = latest_approval(self.conn, proposal_id)
            exceptions = []
            if approval is None or approval.revoked_at is not None or not (approval.approved_at <= filled_at <= approval.expires_at):
                exceptions.append("EXECUTED_WITHOUT_VALID_APPROVAL")
            if quantity > proposal.quantity:
                exceptions.append("QUANTITY_ABOVE_PROPOSAL")
            if proposal.limit_price is not None and (
                (proposal.side is Side.BUY and price > proposal.limit_price)
                or (proposal.side is Side.SELL and price < proposal.limit_price)):
                exceptions.append("PRICE_OUTSIDE_PROPOSED_LIMIT")
            row = self.conn.execute("SELECT order_id FROM orders WHERE proposal_id=?", (proposal_id,)).fetchone()
            if row is None:
                order_id = f"ORD-{uuid.uuid4().hex[:12]}"
                self.conn.execute(
                    "INSERT INTO orders(order_id, client_order_id, proposal_id, approval_id, account_id, instrument_id,"
                    " side, order_type, quantity, limit_price, est_notional_base, state, broker, submit_attempts,"
                    " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (order_id, f"IA-{stored_hash[:24]}", proposal_id,
                     approval.approval_id if approval else self._placeholder_approval(proposal, now),
                     self.account.account_id, proposal.instrument_id, proposal.side.value, proposal.order_type.value,
                     str(max(quantity, proposal.quantity)),
                     None if proposal.limit_price is None else str(proposal.limit_price),
                     str(proposal.est_notional_base), OrderState.SUBMITTING.value, "MANUAL", 1, iso(now), iso(now)))
                self.conn.execute("INSERT INTO order_transitions(order_id, from_state, to_state, reason, at) VALUES (?,?,?,?,?)",
                                  (order_id, None, OrderState.SUBMITTING.value, f"{actor}: entered manually at broker", iso(now)))
                self.conn.execute("UPDATE proposals SET status='EXECUTED' WHERE proposal_id=?", (proposal_id,))
                prior_fills: tuple = ()
            else:
                order_id = row["order_id"]
                prior_fills = tuple(
                    BrokerFill(r["broker_fill_id"], to_decimal(r["quantity"]), to_decimal(r["price"]),
                               to_decimal(r["fees"]), datetime.fromisoformat(r["filled_at"]))
                    for r in self.conn.execute("SELECT * FROM fills WHERE order_id=?", (order_id,)))
            n = len(prior_fills) + 1
            fill = BrokerFill(f"MANUAL-{order_id}-{n}", quantity, price, fees, filled_at)
            fills = prior_fills + (fill,)
            filled = sum((f.quantity for f in fills), ZERO)
            st = BrokerOrderStatus(broker_order_id=f"MANUAL-{order_id}", client_order_id=f"IA-{stored_hash[:24]}",
                                   status="FILLED" if complete else "PARTIALLY_FILLED", filled_quantity=filled, fills=fills)
            state = self._apply_status(order_id, st, now)
            audit.record(self.conn, actor=actor, event_type="MANUAL_EXECUTION_RECORDED", now=now,
                         input_refs=(proposal_id,), output_refs=(order_id,), policy_version=self.policy.version,
                         reasons=tuple(exceptions), payload={"policy_exception": bool(exceptions)})
        return SubmitResult(order_id, state, None, "recorded" + (f" with exceptions {exceptions}" if exceptions else ""))

    def _placeholder_approval(self, proposal, now) -> str:
        """Orders need an approval row; a manual execution without one is recorded
        against an explicit 'UNAPPROVED' marker approval so the gap stays visible."""
        aid = f"APR-NONE-{proposal.proposal_id}"
        self.conn.execute(
            "INSERT OR IGNORE INTO approvals(approval_id, proposal_id, proposal_hash, policy_version, approval_json,"
            " approved_at, expires_at, revoked_at) VALUES (?,?,?,?,?,?,?,?)",
            (aid, proposal.proposal_id, proposal.content_hash, proposal.policy_version, "{\"unapproved\": true}",
             iso(now), iso(now), iso(now)))
        return aid

    def _reserve(self, order_id, kind, currency, instrument_id, amount: Decimal, now) -> None:
        self.conn.execute(
            "INSERT INTO reservations(reservation_id, order_id, account_id, kind, currency, instrument_id, amount,"
            " active, created_at) VALUES (?,?,?,?,?,?,?,1,?)",
            (f"RSV-{uuid.uuid4().hex[:12]}", order_id, self.account.account_id, kind, currency, instrument_id,
             str(amount), iso(now)),
        )

    def _order_row(self, order_id: str):
        return self.conn.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()

    def _request(self, row) -> BrokerOrderRequest:
        return BrokerOrderRequest(
            client_order_id=row["client_order_id"], account_ref=row["account_id"], instrument_id=row["instrument_id"],
            side=Side(row["side"]), quantity=to_decimal(row["quantity"]), order_type=row["order_type"],
            limit_price=None if row["limit_price"] is None else to_decimal(row["limit_price"]),
            currency=self.instruments[row["instrument_id"]].currency,
        )

    def _send(self, order_id: str) -> SubmitResult:
        now = self.clock()
        row = self._order_row(order_id)
        # Second kill-switch check: nothing has been sent yet, so it is safe to stop here.
        if kill_switch_on(self.conn):
            with transaction(self.conn):
                self._transition(order_id, OrderState.REJECTED, "kill switch active before send", now)
                self._release_all(order_id, now)
                self._outbox(order_id, "DONE", now)
            return SubmitResult(order_id, OrderState.REJECTED, None, "kill switch active; not sent")
        try:
            status = self.broker.submit_order(self._request(row))
        except BrokerTimeout as exc:
            with transaction(self.conn):
                self._transition(order_id, OrderState.SUBMISSION_UNKNOWN, f"timeout: {exc}", now)
                self._outbox(order_id, "UNKNOWN", now)
            return self.resolve_unknown(order_id)
        except BrokerRejected as exc:
            with transaction(self.conn):
                self._transition(order_id, OrderState.REJECTED, f"broker rejected: {exc}", now)
                self._release_all(order_id, now)
                self._outbox(order_id, "DONE", now)
            return SubmitResult(order_id, OrderState.REJECTED, None, str(exc))
        with transaction(self.conn):
            self._outbox(order_id, "SENT", now)
            st = self._apply_status(order_id, status, now)
        return SubmitResult(order_id, st, None, "submitted")

    def _outbox(self, order_id: str, status: str, now: datetime) -> None:
        self.conn.execute("UPDATE outbox SET status=?, updated_at=? WHERE order_id=?", (status, iso(now), order_id))

    # ---------------------------------------------------------------- recovery
    def resolve_unknown(self, order_id: str) -> SubmitResult:
        """Reconcile an ambiguous submission with the broker before any retry."""
        now = self.clock()
        row = self._order_row(order_id)
        caps = self.broker.capabilities()
        ok = {CapabilityStatus.SUPPORTED_AUTHORIZED, CapabilityStatus.SIMULATED}
        found: BrokerOrderStatus | None = None
        lookup_ok = caps.get(Capability.LOOKUP_BY_CLIENT_ID) in ok
        if lookup_ok:
            try:
                found = self.broker.find_by_client_id(row["client_order_id"])
            except (BrokerTimeout, BrokerCapabilityError):
                lookup_ok = False
        if found is not None:
            with transaction(self.conn):
                self._outbox(order_id, "SENT", now)
                st = self._apply_status(order_id, found, now)
            return SubmitResult(order_id, st, None, "found at broker after ambiguous submission")
        dedupe_ok = caps.get(Capability.DEDUPLICATES_CLIENT_ID) in ok
        if lookup_ok and dedupe_ok and row["submit_attempts"] < MAX_SUBMIT_ATTEMPTS and not kill_switch_on(self.conn):
            with transaction(self.conn):
                self._transition(order_id, OrderState.SUBMITTING, "broker confirmed absent; retry with same client id",
                                 now, submit_attempts=row["submit_attempts"] + 1)
                self._outbox(order_id, "PENDING", now)
            return self._send(order_id)
        with transaction(self.conn):
            self._transition(order_id, OrderState.FROZEN_FOR_REVIEW,
                             "ambiguous submission; broker lookup/dedup unavailable or attempts exhausted", now)
            self._outbox(order_id, "FROZEN", now)
        return SubmitResult(order_id, OrderState.FROZEN_FOR_REVIEW, None,
                            "FROZEN: check the broker manually; reservations kept until resolved")

    def recover(self) -> dict[str, int]:
        """Run at startup. The system stays paused until this and reconciliation succeed."""
        now = self.clock()
        counts = {"pending_or_unknown": 0, "synced": 0}
        for r in self.conn.execute("SELECT o.order_id, o.state, x.status FROM outbox x JOIN orders o ON o.order_id=x.order_id "
                                   "WHERE x.status IN ('PENDING','UNKNOWN')").fetchall():
            counts["pending_or_unknown"] += 1
            if r["state"] == OrderState.SUBMITTING.value:
                with transaction(self.conn):
                    self._transition(r["order_id"], OrderState.SUBMISSION_UNKNOWN, "crash recovery: possibly sent", now)
            self.resolve_unknown(r["order_id"])
        for r in self.conn.execute("SELECT order_id, broker_order_id FROM orders WHERE state IN (?,?,?)",
                                   (OrderState.ACKNOWLEDGED.value, OrderState.PARTIALLY_FILLED.value,
                                    OrderState.CANCEL_PENDING.value)).fetchall():
            if r["broker_order_id"]:
                st = self.broker.get_order(r["broker_order_id"])
                with transaction(self.conn):
                    self._apply_status(r["order_id"], st, now)
                counts["synced"] += 1
        return counts

    # ------------------------------------------------------------------ cancel
    def cancel(self, order_id: str) -> SubmitResult:
        now = self.clock()
        row = self._order_row(order_id)
        if OrderState(row["state"]) not in (OrderState.ACKNOWLEDGED, OrderState.PARTIALLY_FILLED, OrderState.CANCEL_PENDING):
            return SubmitResult(order_id, OrderState(row["state"]), None, "not cancellable in this state")
        with transaction(self.conn):
            if row["state"] != OrderState.CANCEL_PENDING.value:
                self._transition(order_id, OrderState.CANCEL_PENDING, "cancel requested", now)
        try:
            st = self.broker.cancel_order(row["broker_order_id"])
        except BrokerTimeout:
            return SubmitResult(order_id, OrderState.CANCEL_PENDING, None,
                                "cancel outcome unknown; order may still be live until the broker confirms")
        with transaction(self.conn):
            state = self._apply_status(order_id, st, now)
        return SubmitResult(order_id, state, None, "cancel processed by broker")

    def resolve_frozen(self, order_id: str, *, broker_has_order: bool, actor: str,
                       broker_status: BrokerOrderStatus | None = None) -> OrderState:
        """Human resolution of a frozen order after checking the broker directly."""
        now = self.clock()
        row = self._order_row(order_id)
        if row["state"] != OrderState.FROZEN_FOR_REVIEW.value:
            raise ExecutionBlocked(None, "order is not frozen")
        with transaction(self.conn):
            audit.record(self.conn, actor=actor, event_type="FROZEN_ORDER_RESOLVED", now=now,
                         input_refs=(order_id,), payload={"broker_has_order": broker_has_order})
            if not broker_has_order:
                self._transition(order_id, OrderState.REJECTED, f"{actor}: confirmed not at broker", now)
                self._release_all(order_id, now)
                self._outbox(order_id, "DONE", now)
                return OrderState.REJECTED
            if broker_status is None:
                raise ExecutionBlocked(None, "provide the broker's order status")
            return self._apply_status(order_id, broker_status, now)

    def poll(self, order_id: str) -> OrderState:
        row = self._order_row(order_id)
        st = self.broker.get_order(row["broker_order_id"])
        with transaction(self.conn):
            return self._apply_status(order_id, st, self.clock())

    # ------------------------------------------------------------ fill effects
    def _apply_status(self, order_id: str, st: BrokerOrderStatus, now: datetime) -> OrderState:
        row = self._order_row(order_id)
        if row["broker_order_id"] is None:
            self.conn.execute("UPDATE orders SET broker_order_id=? WHERE order_id=?", (st.broker_order_id, order_id))
        known = {r[0] for r in self.conn.execute("SELECT broker_fill_id FROM fills WHERE order_id=?", (order_id,))}
        side = Side(row["side"])
        inst = self.instruments[row["instrument_id"]]
        snap_id = internal_book(self.conn, self.account.account_id).snapshot_id
        new_fills = 0
        for f in st.fills:
            if f.broker_fill_id in known:
                continue
            new_fills += 1
            fid = f"FIL-{uuid.uuid4().hex[:12]}"
            self.conn.execute(
                "INSERT INTO fills(fill_id, order_id, broker_fill_id, quantity, price, currency, fees, filled_at,"
                " book_snapshot_id, recorded_at, fill_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (fid, order_id, f.broker_fill_id, str(f.quantity), str(f.price), inst.currency, str(f.fees),
                 iso(f.filled_at), snap_id, iso(now), "{}"),
            )
            self._apply_fill_cash(order_id, side, inst, f, snap_id, now)
            if side is Side.BUY:
                add_lot(self.conn, self.account.account_id, inst.instrument_id, f.filled_at.date(), f.quantity, fid)
            else:
                uncovered = consume_lots(self.conn, self.account.account_id, inst.instrument_id, f.quantity)
                if uncovered > ZERO:
                    audit.record(self.conn, actor=self.worker_id, event_type="LOTS_INCOMPLETE", now=now,
                                 input_refs=(fid,), reasons=(f"uncovered={uncovered}",))
        filled = st.filled_quantity
        qty = to_decimal(row["quantity"])
        self.conn.execute("UPDATE orders SET filled_quantity=? WHERE order_id=?", (str(filled), order_id))
        self._resize_reservation(order_id, side, qty - filled, qty, now)
        current = OrderState(row["state"])
        target = {
            "OPEN": OrderState.ACKNOWLEDGED, "PARTIALLY_FILLED": OrderState.PARTIALLY_FILLED,
            "FILLED": OrderState.FILLED, "CANCELLED": OrderState.CANCELLED,
            "REJECTED": OrderState.REJECTED, "EXPIRED": OrderState.EXPIRED,
        }[st.status]
        if current is OrderState.CANCEL_PENDING and target in (OrderState.ACKNOWLEDGED, OrderState.PARTIALLY_FILLED):
            target = OrderState.CANCEL_PENDING  # cancel requested but not yet confirmed by the broker
        if target is not current:
            self._transition(order_id, target, f"broker status {st.status}; filled {filled}/{qty}", now)
        elif new_fills and target in (OrderState.PARTIALLY_FILLED, OrderState.CANCEL_PENDING):
            self._transition(order_id, target, f"additional fill; filled {filled}/{qty}", now)
        if target in (OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED, OrderState.EXPIRED):
            self._release_all(order_id, now)
            self._outbox(order_id, "DONE", now)
        return target

    def _apply_fill_cash(self, order_id, side, inst: Instrument, f, snap_id, now) -> None:
        base = self.account.base_currency
        amt = fill_cash_effect(side, f.quantity, f.price, f.fees)
        if inst.currency == base:
            add_cash_entry(self.conn, account_id=self.account.account_id, currency=base, amount=amt,
                           entry_type=CashEntryType.BUY if side is Side.BUY else CashEntryType.SELL,
                           trade_date=f.filled_at.date(), source_transaction_id=f.broker_fill_id, now=now,
                           book_snapshot_id=snap_id)
            return
        # Non-base instrument: model an automatic conversion to/from base at the
        # point-in-time FX rate plus the configured conversion cost.
        fx = self.prices.fx_rate(inst.currency, base, f.filled_at)
        if fx is None:
            raise ExecutionBlocked(None, f"missing FX {inst.currency}->{base} at fill time")
        base_amt = amt * fx
        cost = abs(base_amt) * self.costs.fx_cost_bps / BPS
        add_cash_entry(self.conn, account_id=self.account.account_id, currency=base, amount=base_amt - cost,
                       entry_type=CashEntryType.BUY if side is Side.BUY else CashEntryType.SELL,
                       trade_date=f.filled_at.date(), source_transaction_id=f.broker_fill_id, now=now,
                       book_snapshot_id=snap_id)

    def _resize_reservation(self, order_id: str, side: Side, remaining: Decimal, qty: Decimal, now) -> None:
        row = self.conn.execute("SELECT reservation_id, amount, kind FROM reservations WHERE order_id=? AND active=1",
                                (order_id,)).fetchone()
        if row is None:
            return
        if row["kind"] == "QUANTITY":
            new = remaining
        else:
            orig = to_decimal(self._order_row(order_id)["est_notional_base"])
            new = orig * remaining / qty if qty else ZERO
        self.conn.execute("UPDATE reservations SET amount=? WHERE reservation_id=?", (str(max(new, ZERO)), row["reservation_id"]))

    def _release_all(self, order_id: str, now: datetime) -> None:
        self.conn.execute("UPDATE reservations SET active=0, released_at=? WHERE order_id=? AND active=1",
                          (iso(now), order_id))


# ---------------------------------------------------------------------------
# Kill switch and pause
# ---------------------------------------------------------------------------


def set_kill_switch(conn: sqlite3.Connection, on: bool, actor: str, now: datetime) -> list[str]:
    """Returns the ids of orders that may still be live at the broker."""
    with transaction(conn):
        set_state(conn, "kill_switch", "on" if on else "off", actor, now)
        audit.record(conn, actor=actor, event_type="KILL_SWITCH_ON" if on else "KILL_SWITCH_OFF", now=now)
    return [r[0] for r in conn.execute(
        "SELECT order_id FROM orders WHERE state IN (%s)" % ",".join("?" * len(OPEN_STATES)),
        tuple(s.value for s in OPEN_STATES))]


def pause(conn: sqlite3.Connection, reason: str, actor: str, now: datetime) -> None:
    with transaction(conn):
        set_state(conn, "paused_reason", reason, actor, now)
        audit.record(conn, actor=actor, event_type="SYSTEM_PAUSED", now=now, reasons=(reason,))


def unpause(conn: sqlite3.Connection, actor: str, now: datetime) -> None:
    with transaction(conn):
        set_state(conn, "paused_reason", "", actor, now)
        audit.record(conn, actor=actor, event_type="SYSTEM_UNPAUSED", now=now)


def is_paused(conn: sqlite3.Connection) -> bool:
    return bool(get_state(conn, "paused_reason"))


def reservations_summary(conn: sqlite3.Connection, account_id: str):
    return active_reservations(conn, account_id)
