from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from invest_agent.approvals import approve, store_proposal
from invest_agent.context import build_account_context
from invest_agent.db import iso, transaction
from invest_agent.ledger import add_lot, internal_book, load_lots
from invest_agent.policy import ProposalContext, evaluate
from invest_agent.schemas import OrderType, Side, TradeProposal
from invest_agent.strategy import _limit_price


def make_proposal(w, iid: str, side: Side, qty: Decimal, *, limit: Decimal | None = None,
                  ttl_hours: int = 72) -> TradeProposal:
    """Build and store a proposal through the real policy engine."""
    cfg, now = w.cfg, w.clock()
    inst = cfg.instruments[iid]
    obs = w.prices.latest(iid, now)
    lim = limit if limit is not None else _limit_price(obs.close, side, inst, cfg.policy)
    fx = w.prices.fx_rate(inst.currency, "CAD", now)
    gross = qty * lim * fx
    fxc = cfg.costs.fx_cost(gross, inst.currency, "CAD")
    notional = gross + fxc if side is Side.BUY else gross - fxc
    book = internal_book(w.conn, cfg.account.account_id)
    actx = build_account_context(w.conn, cfg.account, cfg.policy, now)
    h = book.holdings.get(iid)
    pctx = ProposalContext(
        instrument=inst, side=side, quantity=qty, order_type=OrderType.LIMIT, limit_price=lim,
        est_notional_base=notional, available_cash_base=book.available_cash("CAD"),
        cash_reserve_required=cfg.policy.cash_reserve_min,
        available_quantity=h.available_quantity if h else Decimal(0), lots=load_lots(w.conn, cfg.account.account_id), post_trade_weight=Decimal("0.1"),
        recent_activity=[], mean_portfolio_value_base=Decimal("50000"), prices=w.prices, base_currency="CAD",
    )
    decision = evaluate(actx, pctx)
    run_id = f"REV-{uuid.uuid4().hex[:8]}"
    p = TradeProposal(
        proposal_id=f"PRP-{uuid.uuid4().hex[:12]}", account_id=cfg.account.account_id, review_run_id=run_id,
        portfolio_snapshot_id=book.snapshot_id, policy_version=cfg.policy.version, policy_hash=cfg.policy.content_hash,
        instrument_id=iid, side=side, quantity=qty, currency=inst.currency, order_type=OrderType.LIMIT,
        limit_price=lim, reference_price=obs.close, reference_price_at=obs.observed_at, est_notional=qty * lim,
        est_fees=Decimal(0), est_fx_cost_base=fxc, est_notional_base=notional, weight_before=Decimal("0.1"),
        weight_after_est=Decimal("0.1"), strategy="test", reason="test", decision=decision, created_at=now,
        expires_at=now + timedelta(hours=ttl_hours),
    )
    with transaction(w.conn):
        w.conn.execute(
            "INSERT INTO review_runs(review_run_id, account_id, review_key, snapshot_id, policy_version, outcome,"
            " result_json, created_at, superseded_by) VALUES (?,?,?,?,?,?,?,?,?)",
            (run_id, cfg.account.account_id, f"test-{run_id}", book.snapshot_id, cfg.policy.version, "TEST", "{}",
             iso(now), "test"),
        )
        store_proposal(w.conn, p)
    return p


def approve_p(w, p: TradeProposal, **kw):
    return approve(w.conn, proposal_id=p.proposal_id, expected_hash=p.content_hash, approver="tester",
                   policy=w.cfg.policy, now=w.clock(), **kw)


def seed_lots(w, iid: str, qty: Decimal, days_ago: int = 400):
    with transaction(w.conn):
        add_lot(w.conn, w.cfg.account.account_id, iid, (w.clock.t - timedelta(days=days_ago)).date(), qty, "seed")


def order_row(w, order_id):
    return w.conn.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()


def active_reservations(w):
    return w.conn.execute("SELECT * FROM reservations WHERE active=1").fetchall()
