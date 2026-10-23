"""Execution, recovery and kill-switch behaviour against the paper broker."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D

import pytest

from helpers import active_reservations, approve_p, make_proposal, order_row, seed_lots
from invest_agent.approvals import ApprovalError, revoke
from invest_agent.broker.paper import PaperBroker
from invest_agent.config import AppConfig, register
from invest_agent.execution import ExecutionBlocked, LockBusy, set_kill_switch
from invest_agent.ledger import internal_book
from invest_agent.schemas import OperationalMode, OrderState, Side


def test_happy_path_partial_fill_then_cancel(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("50"))
    approve_p(world, p)
    svc = world.service()
    r = svc.submit(p.proposal_id)
    assert r.state is OrderState.ACKNOWLEDGED
    row = order_row(world, r.order_id)
    res = active_reservations(world)
    assert len(res) == 1 and D(res[0]["amount"]) == p.est_notional_base

    world.broker.simulate_fill(row["broker_order_id"], D("20"), p.limit_price, at=world.clock())
    assert svc.poll(r.order_id) is OrderState.PARTIALLY_FILLED
    remaining = D(active_reservations(world)[0]["amount"])
    assert remaining == p.est_notional_base * D(30) / D(50)

    c = svc.cancel(r.order_id)
    assert c.state is OrderState.CANCELLED
    assert active_reservations(world) == []
    book = internal_book(world.conn, world.cfg.account.account_id)
    assert book.holdings["HYP-CA-BOND"].quantity == D("470")
    assert book.cash["CAD"] == D("6200.00") - D("20") * p.limit_price
    # Internal book matches broker after the partial fill + cancel.
    assert world.reconcile_with_broker().status.value == "RECONCILED"


def test_duplicate_submission_is_not_resent(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    svc = world.service()
    first = svc.submit(p.proposal_id)
    second = svc.submit(p.proposal_id)
    assert second.order_id == first.order_id
    assert world.broker.submit_calls == 1
    assert "not resubmitted" in second.message


def test_timeout_after_acceptance_is_reconciled_not_resent(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    world.broker.faults.timeout_after_accept = 1
    r = world.service().submit(p.proposal_id)
    assert r.state is OrderState.ACKNOWLEDGED
    assert world.broker.submit_calls == 1
    assert len(world.broker.orders) == 1


def test_timeout_before_acceptance_retries_with_same_client_id(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    world.broker.faults.timeout_before_accept = 1
    r = world.service().submit(p.proposal_id)
    assert r.state is OrderState.ACKNOWLEDGED
    assert world.broker.submit_calls == 2
    assert len(world.broker.orders) == 1
    assert order_row(world, r.order_id)["submit_attempts"] == 2


def test_ambiguous_submission_without_lookup_is_frozen(world):
    nolookup = PaperBroker(cash=dict(world.broker.cash), positions=dict(world.broker.positions),
                           supports_client_lookup=False)
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    nolookup.faults.timeout_after_accept = 1
    svc = world.service(broker=nolookup)
    r = svc.submit(p.proposal_id)
    assert r.state is OrderState.FROZEN_FOR_REVIEW
    assert nolookup.submit_calls == 1
    assert len(active_reservations(world)) == 1  # capacity stays reserved while ambiguous
    again = svc.submit(p.proposal_id)
    assert nolookup.submit_calls == 1 and again.order_id == r.order_id
    # Human checks the broker and confirms the order exists.
    bo = next(iter(nolookup.orders.values()))
    assert svc.resolve_frozen(r.order_id, broker_has_order=True, actor="user:test",
                              broker_status=bo.view()) is OrderState.ACKNOWLEDGED


def test_crash_after_intent_before_send_recovers_without_duplicate(world, monkeypatch):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    svc = world.service()

    def crash(order_id):
        raise KeyboardInterrupt("process killed")

    monkeypatch.setattr(svc, "_send", crash)
    with pytest.raises(KeyboardInterrupt):
        svc.submit(p.proposal_id)
    row = world.conn.execute("SELECT state FROM orders").fetchone()
    assert row["state"] == "SUBMITTING"
    counts = world.service("w2").recover()
    assert counts["pending_or_unknown"] == 1
    assert world.conn.execute("SELECT state FROM orders").fetchone()["state"] == "ACKNOWLEDGED"
    assert len(world.broker.orders) == 1


def test_crash_after_broker_accept_recovers_by_lookup(world, monkeypatch):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    svc = world.service()
    orig = svc._apply_status

    def crash(*a, **k):
        raise KeyboardInterrupt("killed after broker accepted")

    monkeypatch.setattr(svc, "_apply_status", crash)
    with pytest.raises(KeyboardInterrupt):
        svc.submit(p.proposal_id)
    assert world.broker.submit_calls == 1
    monkeypatch.setattr(svc, "_apply_status", orig)
    world.service("w2").recover()
    assert world.broker.submit_calls == 1, "must not resend an order the broker already has"
    assert world.conn.execute("SELECT state FROM orders").fetchone()["state"] == "ACKNOWLEDGED"


def test_kill_switch_blocks_new_submissions(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    live = set_kill_switch(world.conn, True, "user:test", world.clock())
    assert live == []
    r = world.service().submit(p.proposal_id)
    assert r.order_id is None and "KILL_SWITCH_ACTIVE" in r.decision.reasons
    assert world.broker.submit_calls == 0


def test_kill_switch_between_intent_and_send(world, monkeypatch):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    svc = world.service()
    orig = svc._send

    def flip_then_send(order_id):
        set_kill_switch(world.conn, True, "user:test", world.clock())
        return orig(order_id)

    monkeypatch.setattr(svc, "_send", flip_then_send)
    r = svc.submit(p.proposal_id)
    assert r.state is OrderState.REJECTED and world.broker.submit_calls == 0
    assert active_reservations(world) == []


def test_kill_switch_reports_orders_still_live(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    r = world.service().submit(p.proposal_id)
    live = set_kill_switch(world.conn, True, "user:test", world.clock())
    assert live == [r.order_id]  # still live until a cancel is confirmed


def test_policy_change_during_approval_blocks(world, cfg):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    new_policy = cfg.policy.model_copy(update={"version": "hyp-2026.10.2", "cash_reserve_min": D("600")})
    new_cfg = AppConfig(cfg.account.model_copy(update={"policy_version": "hyp-2026.10.2"}), new_policy,
                        cfg.instruments, cfg.costs)
    register(world.conn, new_cfg, "user:test", world.clock())
    world.cfg = new_cfg
    r = world.service().submit(p.proposal_id)
    assert r.order_id is None
    assert "APPROVAL_POLICY_MISMATCH" in r.decision.reasons


def test_expired_and_revoked_approvals_block(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    a = approve_p(world, p)
    world.clock.advance(hours=25)
    r = world.service().submit(p.proposal_id)
    assert "APPROVAL_EXPIRED" in r.decision.reasons

    p2 = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("5"))
    a2 = approve_p(world, p2)
    revoke(world.conn, a2.approval_id, "user:test", world.clock())
    r2 = world.service().submit(p2.proposal_id)
    assert r2.order_id is None  # proposal reverted to OPEN; approval revoked
    assert a.approval_id != a2.approval_id


def test_approval_requires_matching_hash(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    with pytest.raises(ApprovalError):
        from invest_agent.approvals import approve
        approve(world.conn, proposal_id=p.proposal_id, expected_hash="0" * 64, approver="x",
                policy=world.cfg.policy, now=world.clock())


def test_reservations_prevent_overspending(world):
    # Two orders that each fit alone but not together.
    p1 = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("150"))
    p2 = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("150"))
    approve_p(world, p1)
    approve_p(world, p2)
    svc = world.service()
    assert svc.submit(p1.proposal_id).state is OrderState.ACKNOWLEDGED
    r2 = svc.submit(p2.proposal_id)
    assert r2.order_id is None and "INSUFFICIENT_AVAILABLE_CASH" in r2.decision.reasons


def test_sell_cannot_exceed_unreserved_holdings(world):
    seed_lots(world, "HYP-CA-EQ", D("400"))
    p1 = make_proposal(world, "HYP-CA-EQ", Side.SELL, D("150"))
    p2 = make_proposal(world, "HYP-CA-EQ", Side.SELL, D("300"))
    approve_p(world, p1)
    approve_p(world, p2)
    svc = world.service()
    assert svc.submit(p1.proposal_id).state is OrderState.ACKNOWLEDGED
    r2 = svc.submit(p2.proposal_id)
    assert "SELL_EXCEEDS_AVAILABLE_HOLDINGS" in r2.decision.reasons


def test_sell_blocked_by_operational_holding_period(world):
    seed_lots(world, "HYP-CA-EQ", D("400"), days_ago=5)
    p = make_proposal(world, "HYP-CA-EQ", Side.SELL, D("10"))
    assert "HOLDING_PERIOD_RESTRICTION" in p.decision.reasons


def test_competing_worker_lock(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    from invest_agent.db import iso
    world.conn.execute("INSERT INTO execution_locks VALUES (?,?,?,?)",
                       (world.cfg.account.account_id, "other", iso(world.clock.t),
                        iso(world.clock.t + timedelta(minutes=5))))
    with pytest.raises(LockBusy):
        world.service("w1").submit(p.proposal_id)
    assert world.broker.submit_calls == 0


def test_cancel_race_fill_wins(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    svc = world.service()
    r = svc.submit(p.proposal_id)
    world.broker.faults.fill_before_cancel = True
    c = svc.cancel(r.order_id)
    assert c.state is OrderState.FILLED
    assert D(order_row(world, r.order_id)["filled_quantity"]) == D("10")
    assert active_reservations(world) == []


def test_cancel_timeout_stays_pending(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    svc = world.service()
    r = svc.submit(p.proposal_id)
    world.broker.faults.cancel_timeout = 1
    c = svc.cancel(r.order_id)
    assert c.state is OrderState.CANCEL_PENDING
    assert len(active_reservations(world)) == 1  # not released until confirmed
    assert svc.poll(r.order_id) is OrderState.CANCELLED
    assert active_reservations(world) == []


def test_fill_then_partial_during_cancel_pending(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    svc = world.service()
    r = svc.submit(p.proposal_id)
    bid = order_row(world, r.order_id)["broker_order_id"]
    world.broker.faults.cancel_timeout = 1
    world.broker.orders[bid].status = "OPEN"
    svc.cancel(r.order_id)  # times out; broker actually cancelled
    assert order_row(world, r.order_id)["state"] == "CANCEL_PENDING"


def test_live_mode_is_unreachable_with_paper_or_stub(world):
    from invest_agent.broker.wealthsimple import WealthsimpleStub
    acct = world.cfg.account.model_copy(update={"mode": OperationalMode.LIVE})
    world.cfg = replace(world.cfg, account=acct)
    with pytest.raises(ExecutionBlocked):
        world.service().submit("anything")
    with pytest.raises(ExecutionBlocked):
        world.service(broker=WealthsimpleStub()).submit("anything")


def test_manual_mode_never_submits(world):
    acct = world.cfg.account.model_copy(update={"mode": OperationalMode.MANUAL})
    world.cfg = replace(world.cfg, account=acct)
    with pytest.raises(ExecutionBlocked):
        world.service().submit("anything")


def test_rejection_releases_reservation(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    world.broker.faults.reject_next = 1
    r = world.service().submit(p.proposal_id)
    assert r.state is OrderState.REJECTED
    assert active_reservations(world) == []


def test_live_blocked_even_if_broker_claims_authorization(world):
    """Invariant: no live submission without verified permission evidence and a complete policy."""
    from invest_agent.broker.base import Capability, CapabilityStatus

    class ClaimsAuthorized(PaperBroker):
        def capabilities(self):
            return {c: CapabilityStatus.SUPPORTED_AUTHORIZED for c in Capability}

    b = ClaimsAuthorized(cash=dict(world.broker.cash), positions=dict(world.broker.positions))
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    world.cfg = replace(world.cfg, account=world.cfg.account.model_copy(update={"mode": OperationalMode.LIVE}))
    r = world.service(broker=b).submit(p.proposal_id)
    assert r.order_id is None
    assert {"UNVERIFIED_INTEGRATION_PERMISSION", "HYPOTHETICAL_ACCOUNT", "POLICY_INCOMPLETE_FOR_LIVE"} <= set(r.decision.reasons)
    assert b.submit_calls == 0
