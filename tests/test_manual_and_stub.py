from __future__ import annotations

from dataclasses import replace
from decimal import Decimal as D

import pytest

from helpers import approve_p, make_proposal
from invest_agent.broker.base import BrokerCapabilityError, Capability, CapabilityStatus
from invest_agent.broker.wealthsimple import WealthsimpleStub
from invest_agent.ledger import internal_book
from invest_agent.schemas import OperationalMode, OrderState, Side


def test_wealthsimple_stub_refuses_everything():
    ws = WealthsimpleStub()
    caps = ws.capabilities()
    assert caps[Capability.SUBMIT_ORDER] is CapabilityStatus.BLOCKED_UNAUTHORIZED
    assert caps[Capability.READ_POSITIONS] is CapabilityStatus.MANUAL
    for call in (lambda: ws.get_positions("a"), lambda: ws.get_cash("a"), lambda: ws.submit_order(None),
                 lambda: ws.cancel_order("x"), lambda: ws.get_order("x"), lambda: ws.find_by_client_id("x")):
        with pytest.raises(BrokerCapabilityError):
            call()


def _manual(world):
    acct = world.cfg.account.model_copy(update={"mode": OperationalMode.MANUAL})
    world.cfg = replace(world.cfg, account=acct)
    return world.service(broker=WealthsimpleStub())


def test_manual_execution_recorded_with_lots_and_cash(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    svc = _manual(world)
    r = svc.record_manual_execution(p.proposal_id, quantity=D("4"), price=p.limit_price, fees=D("0"),
                                    filled_at=world.clock.t, actor="user:test", complete=False)
    assert r.state is OrderState.PARTIALLY_FILLED and "exceptions" not in r.message
    r2 = svc.record_manual_execution(p.proposal_id, quantity=D("6"), price=p.limit_price, fees=D("0"),
                                     filled_at=world.clock.t, actor="user:test")
    assert r2.state is OrderState.FILLED
    book = internal_book(world.conn, world.cfg.account.account_id)
    assert book.holdings["HYP-CA-BOND"].quantity == D("460")
    assert world.conn.execute("SELECT COUNT(*) FROM operational_lots WHERE instrument_id='HYP-CA-BOND'").fetchone()[0] == 2


def test_manual_execution_without_approval_is_a_recorded_exception(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    r = _manual(world).record_manual_execution(p.proposal_id, quantity=D("12"), price=p.limit_price + D("1"),
                                               fees=D("0"), filled_at=world.clock.t, actor="user:test")
    for code in ("EXECUTED_WITHOUT_VALID_APPROVAL", "QUANTITY_ABOVE_PROPOSAL", "PRICE_OUTSIDE_PROPOSED_LIMIT"):
        assert code in r.message
    ev = world.conn.execute("SELECT event_json FROM audit_events WHERE event_type='MANUAL_EXECUTION_RECORDED'").fetchone()[0]
    assert "EXECUTED_WITHOUT_VALID_APPROVAL" in ev
