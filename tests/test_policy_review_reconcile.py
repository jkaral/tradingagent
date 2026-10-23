from __future__ import annotations

from datetime import timedelta
from decimal import Decimal as D

from helpers import make_proposal
from invest_agent.config import AppConfig, register
from invest_agent.context import build_account_context
from invest_agent.ledger import SnapshotInput
from invest_agent.policy import ActivityRecord, ProposalContext, evaluate
from invest_agent.reconcile import accept_snapshot, reconcile
from invest_agent.review import run_review
from invest_agent.schemas import AccountType, OrderType, Outcome, ReconStatus, Side


def _review(w, **kw):
    c = w.cfg
    return run_review(w.conn, account=c.account, policy=c.policy, instruments=c.instruments, prices=w.prices,
                      costs=c.costs, now=w.clock(), **kw)


def _pctx(w, iid="HYP-CA-BOND", side=Side.BUY, qty=D("10"), **kw):
    inst = w.cfg.instruments[iid]
    base = dict(instrument=inst, side=side, quantity=qty, order_type=OrderType.LIMIT, limit_price=D("20.00"),
                est_notional_base=D("200"), available_cash_base=D("6200"), cash_reserve_required=D("500"),
                available_quantity=D("450"), lots=[], post_trade_weight=D("0.2"), recent_activity=[],
                mean_portfolio_value_base=D("50000"), prices=w.prices, base_currency="CAD")
    base.update(kw)
    return ProposalContext(**base)


def test_review_is_idempotent_per_period(world):
    r1 = _review(world)
    r2 = _review(world)
    assert r2.reused and r2.review_run_id == r1.review_run_id
    assert [p.proposal_id for p in r2.proposals] == [p.proposal_id for p in r1.proposals]
    n = world.conn.execute("SELECT COUNT(*) FROM proposals").fetchone()[0]
    assert n == len(r1.proposals)


def test_missed_reviews_do_not_backfill(world):
    _review(world)
    world.clock.advance(days=70)  # skipped a month entirely
    r = _review(world)
    runs = world.conn.execute("SELECT review_key FROM review_runs ORDER BY created_at").fetchall()
    assert [x[0] for x in runs] == ["2026-10", r.review_key] and r.review_key == "2027-01"


def test_force_new_run_supersedes_old_proposals(world):
    r1 = _review(world)
    _review(world, force_new_run=True)
    statuses = {x[0] for x in world.conn.execute(
        "SELECT status FROM proposals WHERE review_run_id=?", (r1.review_run_id,))}
    assert statuses <= {"SUPERSEDED"}


def test_unreconciled_account_blocks_proposals(world):
    now = world.clock()
    bad = SnapshotInput(world.cfg.account.account_id, now, "USER_EXPORT", {"HYP-CA-EQ": D("1")}, {"CAD": D("1")})
    res = reconcile(world.conn, bad, now)
    assert res.status is ReconStatus.MISMATCH
    r = _review(world)
    assert r.outcome == "BLOCKED" and not r.proposals
    accept_snapshot(world.conn, res.snapshot_id, "user:test", "verified against statement", world.clock())
    assert world.conn.execute("SELECT COUNT(*) FROM audit_events WHERE event_type='SNAPSHOT_ACCEPTED_BY_USER'").fetchone()[0] == 1


def test_unknown_account_type_blocks(world):
    acct = world.cfg.account.model_copy(update={"account_type": AccountType.UNKNOWN})
    actx = build_account_context(world.conn, acct, world.cfg.policy, world.clock())
    assert "UNKNOWN_ACCOUNT_TYPE" in evaluate(actx).reasons


def test_policy_mismatch_blocks(world, cfg):
    newp = cfg.policy.model_copy(update={"version": "hyp-2026.10.9"})
    register(world.conn, AppConfig(cfg.account.model_copy(update={"policy_version": "hyp-2026.10.9"}), newp,
                                   cfg.instruments, cfg.costs), "user:test", world.clock())
    r = _review(world)  # world.cfg still has the OLD policy
    assert r.outcome == "BLOCKED"
    assert "POLICY_MISMATCH" in str(r.account_decision)


def test_stale_price_and_fx_block(world):
    world.clock.advance(days=10)
    actx = build_account_context(world.conn, world.cfg.account, world.cfg.policy, world.clock())
    d = evaluate(actx, _pctx(world, "HYP-US-EQ"))
    assert "STALE_PRICE" in d.reasons and "STALE_FX" in d.reasons
    assert d.outcome is Outcome.BLOCK


def test_unapproved_security_and_increment_checks(world, cfg):
    actx = build_account_context(world.conn, cfg.account, cfg.policy.model_copy(update={}), world.clock())
    d = evaluate(actx, _pctx(world, qty=D("10.5"), limit_price=D("20.005")))
    assert {"UNSUPPORTED_QUANTITY_INCREMENT", "UNSUPPORTED_PRICE_INCREMENT", "FRACTIONAL_NOT_SUPPORTED_FOR_ORDER_TYPE"} <= set(d.reasons)


def test_concentration_and_cash(world):
    actx = build_account_context(world.conn, world.cfg.account, world.cfg.policy, world.clock())
    d = evaluate(actx, _pctx(world, post_trade_weight=D("0.5"), est_notional_base=D("6000")))
    assert {"EXCESS_CONCENTRATION", "INSUFFICIENT_AVAILABLE_CASH"} <= set(d.reasons)


def test_rolling_limits_count_pending_orders(world):
    now = world.clock()
    actx = build_account_context(world.conn, world.cfg.account, world.cfg.policy, now)
    pending = [ActivityRecord(now.date() - timedelta(days=i), Side.BUY, D("100")) for i in range(8)]
    d = evaluate(actx, _pctx(world, recent_activity=pending))
    assert "ROLLING_LIMIT_ORDER_COUNT" in d.reasons
    big = [ActivityRecord(now.date() - timedelta(days=100), Side.BUY, D("30000"))]
    d2 = evaluate(actx, _pctx(world, recent_activity=big))
    assert "ROLLING_LIMIT_GROSS_TRADED_FRACTION" in d2.reasons


def test_drawdown_pauses_new_proposals_without_liquidation(world):
    acct = world.cfg.account.account_id
    world.conn.execute("INSERT INTO valuation_history VALUES (?,?,?,?,?)", (acct, "2026-09-01T00:00:00+00:00", "100000", "0", "t"))
    world.conn.execute("INSERT INTO valuation_history VALUES (?,?,?,?,?)", (acct, "2026-10-01T00:00:00+00:00", "70000", "0", "t"))
    r = _review(world)
    assert r.outcome == "BLOCKED" and not r.proposals
    assert "DRAWDOWN_REVIEW_PAUSE" in str(r.account_decision)
    assert world.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0  # nothing sold


def test_contributions_do_not_count_as_drawdown(world):
    acct = world.cfg.account.account_id
    world.conn.execute("INSERT INTO valuation_history VALUES (?,?,?,?,?)", (acct, "2026-09-01T00:00:00+00:00", "100000", "0", "t"))
    # withdrawal of 30k: value falls but time-weighted return is ~0
    world.conn.execute("INSERT INTO valuation_history VALUES (?,?,?,?,?)", (acct, "2026-10-01T00:00:00+00:00", "70000", "-30000", "t"))
    r = _review(world)
    assert "DRAWDOWN_REVIEW_PAUSE" not in str(r.account_decision)


def test_live_activation_blocked_without_permission(world):
    actx = build_account_context(world.conn, world.cfg.account, world.cfg.policy, world.clock())
    from invest_agent.policy import live_activation_checks
    codes = {c.code for c in live_activation_checks(actx)}
    assert {"UNVERIFIED_INTEGRATION_PERMISSION", "BROKER_SUBMIT_NOT_AUTHORIZED", "POLICY_INCOMPLETE_FOR_LIVE",
            "HYPOTHETICAL_ACCOUNT"} <= codes


def test_no_tax_safe_language_in_decisions(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    text = p.decision.model_dump_json().upper()
    for banned in ("TAX_SAFE", "TAX SAFE", "CRA_APPROVED", "CRA APPROVED", "SAFE HARBOUR", "SAFE_HARBOR"):
        assert banned not in text


def test_no_action_is_explicit(world):
    from dataclasses import replace
    pol = world.cfg.policy.model_copy(update={"cash_reserve_min": D("100000")})
    world.cfg = replace(world.cfg, policy=pol)
    from invest_agent.config import register as reg
    reg(world.conn, replace(world.cfg, policy=pol.model_copy(update={"version": "nx"}),
                            account=world.cfg.account.model_copy(update={"policy_version": "nx"})), "t", world.clock())
    world.cfg = replace(world.cfg, policy=pol.model_copy(update={"version": "nx"}),
                        account=world.cfg.account.model_copy(update={"policy_version": "nx"}))
    r = _review(world)
    assert r.outcome == "NO_ACTION" and not r.proposals
