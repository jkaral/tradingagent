"""Command-line interface.

Typical offline flow (manual-proposal mode):
    invest-agent init
    invest-agent register --config my-config.toml
    invest-agent load-prices --prices prices.csv --fx fx.csv
    invest-agent import-holdings --config my-config.toml --file holdings.csv --as-of 2026-10-23T16:00:00-04:00
    invest-agent review --config my-config.toml
    invest-agent approve --config my-config.toml --proposal PRP-... --hash <sha256> --approver me
    (enter the order yourself in the broker app)
    invest-agent record-fill --config my-config.toml --proposal PRP-... --quantity 10 --price 20.41
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from . import audit
from .activity import Trade, build, last_12_months
from .approvals import ApprovalError, approve, revoke
from .backtest import BacktestConfig, compare
from .broker.paper import PaperBroker, load_state, save_state
from .broker.wealthsimple import WealthsimpleStub
from .config import load_config, register
from .db import backup, connect, open_db, transaction
from .execution import ExecutionService, is_paused, pause, set_kill_switch, unpause
from .importers import read_activity_csv, read_holdings_csv
from .ledger import SnapshotInput, add_lot, internal_book
from .marketdata import read_fx_csv, read_prices_csv, read_prices_parquet, write_prices_csv, write_prices_parquet
from .money import to_decimal
from .reconcile import accept_snapshot, reconcile
from .report import activity_report_md, proposal_report, tax_report_md
from .review import run_review
from .schemas import OperationalMode
from .store import load_pricebook, store_observations
from .synthetic import generate
from .tax import TaxEvent, compute

DEFAULT_DB = "var/invest-agent.db"
DEFAULT_PAPER = "var/paper-broker.json"


def _now(args) -> datetime:
    if getattr(args, "now", None):
        dt = datetime.fromisoformat(args.now)
        if dt.tzinfo is None:
            raise SystemExit("--now must include a timezone offset")
        return dt.astimezone(UTC)
    return datetime.now(UTC)


def _db(args):
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    return open_db(args.db)


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


# ---------------------------------------------------------------------------


def cmd_init(args):
    conn = _db(args)
    print(f"database ready at {args.db}")
    conn.close()


def cmd_register(args):
    conn = _db(args)
    cfg = load_config(args.config)
    for c in register(conn, cfg, "user:cli", _now(args)):
        print(c)
    if cfg.account.hypothetical or cfg.policy.hypothetical:
        print("NOTE: configuration is marked HYPOTHETICAL (paper/demo only).")
    missing = cfg.policy.missing_for_live()
    print("live activation: BLOCKED (" + ", ".join(missing + ["no authorised broker integration"]) + ")")


def cmd_generate_sample_data(args):
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    obs, fx = generate(date.fromisoformat(args.start), date.fromisoformat(args.end), seed=args.seed)
    write_prices_csv(out / "prices.synthetic.csv", obs)
    with open(out / "fx.synthetic.csv", "w", encoding="utf-8") as fh:
        fh.write("base,quote,rate,observed_at,available_at,provider\n")
        for f in fx:
            fh.write(f"{f.base},{f.quote},{f.rate},{f.observed_at.isoformat()},{f.available_at.isoformat()},{f.provider}\n")
    try:
        write_prices_parquet(out / "prices.synthetic.parquet", obs)
    except ImportError:
        print("pyarrow not installed; skipped Parquet output")
    print(f"wrote {len(obs)} SYNTHETIC observations and {len(fx)} FX rates to {out}")


def cmd_load_prices(args):
    conn = _db(args)
    now = _now(args)
    p = Path(args.prices)
    obs = read_prices_parquet(p, now) if p.suffix == ".parquet" else read_prices_csv(p, now)
    fx = read_fx_csv(args.fx) if args.fx else []
    n = store_observations(conn, obs, fx)
    print(f"stored {n} new observations ({len(obs)} read), {len(fx)} FX rates")


def cmd_import_holdings(args):
    conn = _db(args)
    cfg = load_config(args.config)
    now = _now(args)
    as_of = datetime.fromisoformat(args.as_of)
    if as_of.tzinfo is None:
        raise SystemExit("--as-of must include a timezone offset")
    imp = read_holdings_csv(args.file, cfg.instruments)
    first = internal_book(conn, cfg.account.account_id) is None
    res = reconcile(conn, SnapshotInput(cfg.account.account_id, as_of, "USER_EXPORT", imp.positions, imp.cash), now,
                    unknown_rows=imp.unknown_rows, actor="user:cli")
    if first and res.status.value == "BASELINE":
        _baseline_lots(conn, cfg, args.file, as_of)
    _print({"status": res.status.value, "snapshot_id": res.snapshot_id, "file_sha256": imp.source_file_sha256,
            "position_diffs": {k: [str(a), str(b)] for k, (a, b) in res.position_diffs.items()},
            "cash_diffs": {k: [str(a), str(b)] for k, (a, b) in res.cash_diffs.items()}, "notes": res.notes})


def _baseline_lots(conn, cfg, path, as_of):
    """Operational lots for the holding-period rule. Uses the optional
    'acquired_on' column; otherwise the import date (conservative)."""
    import csv

    from .importers import resolve

    with open(path, newline="", encoding="utf-8-sig") as fh, transaction(conn):
        for row in csv.DictReader(fh):
            if row.get("symbol") == "CASH":
                continue
            inst = resolve(cfg.instruments, row["symbol"], row.get("exchange", ""))
            if inst is None:
                continue
            acq = date.fromisoformat(row["acquired_on"]) if row.get("acquired_on") else as_of.date()
            add_lot(conn, cfg.account.account_id, inst.instrument_id, acq, to_decimal(row["quantity"]), "baseline-import")


def cmd_accept_snapshot(args):
    conn = _db(args)
    accept_snapshot(conn, args.snapshot, "user:cli", args.note, _now(args))
    print("snapshot accepted as reconciled (recorded in audit log)")


def cmd_review(args):
    conn = _db(args)
    cfg = load_config(args.config)
    prices = load_pricebook(conn)
    res = run_review(conn, account=cfg.account, policy=cfg.policy, instruments=cfg.instruments, prices=prices,
                     costs=cfg.costs, now=_now(args), actor="user:cli", force_new_run=args.force_new_run)
    md = proposal_report(res, cfg.instruments, mode=cfg.account.mode.value,
                         hypothetical=cfg.account.hypothetical or cfg.policy.hypothetical)
    out = Path(args.report_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"review-{cfg.account.account_id}-{res.review_key}.md"
    path.write_text(md, encoding="utf-8")
    print(md)
    print(f"report written to {path}")


def cmd_approve(args):
    conn = _db(args)
    cfg = load_config(args.config)
    try:
        a = approve(conn, proposal_id=args.proposal, expected_hash=args.hash, approver=args.approver,
                    policy=cfg.policy, now=_now(args))
    except ApprovalError as exc:
        raise SystemExit(f"approval refused: {exc}")
    _print(json.loads(a.model_dump_json()))


def cmd_revoke(args):
    conn = _db(args)
    revoke(conn, args.approval, "user:cli", _now(args))
    print("revoked")


def _service(conn, cfg, broker, args):
    return ExecutionService(conn, broker, cfg.account, cfg.policy, cfg.instruments, load_pricebook(conn), cfg.costs,
                            lambda: _now(args), worker_id="cli")


def _paper_broker(args, cfg, conn) -> PaperBroker:
    p = Path(args.paper_state)
    if p.exists():
        return load_state(p)
    book = internal_book(conn, cfg.account.account_id)
    if book is None:
        raise SystemExit("no reconciled snapshot to seed the paper broker; import holdings first")
    b = PaperBroker(dict(book.cash), {k: h.quantity for k, h in book.holdings.items()})
    p.parent.mkdir(parents=True, exist_ok=True)
    save_state(b, p)
    return b


def cmd_paper_submit(args):
    conn = _db(args)
    cfg = load_config(args.config)
    if cfg.account.mode is not OperationalMode.PAPER:
        raise SystemExit("paper-submit requires mode = PAPER")
    broker = _paper_broker(args, cfg, conn)
    now = _now(args)
    # Restart into a paused state until recovery and reconciliation succeed.
    pause(conn, "startup: awaiting recovery and reconciliation", "system", now)
    svc = _service(conn, cfg, broker, args)
    counts = svc.recover()
    rec = reconcile(conn, SnapshotInput(cfg.account.account_id, now, "PAPER_BROKER",
                                        {p.instrument_id: p.quantity for p in broker.get_positions("x")},
                                        broker.get_cash("x")), now)
    if rec.status.value not in ("RECONCILED", "BASELINE"):
        save_state(broker, args.paper_state)
        raise SystemExit(f"reconciliation {rec.status.value}; staying paused. diffs={rec.position_diffs} {rec.cash_diffs}")
    unpause(conn, "system", now)
    r = svc.submit(args.proposal)
    save_state(broker, args.paper_state)
    _print({"recovery": counts, "order_id": r.order_id, "state": r.state, "message": r.message,
            "blocked_reasons": r.decision.reasons if r.decision else []})


def cmd_paper_fill(args):
    conn = _db(args)
    cfg = load_config(args.config)
    broker = _paper_broker(args, cfg, conn)
    row = conn.execute("SELECT broker_order_id FROM orders WHERE order_id=?", (args.order,)).fetchone()
    if row is None or row[0] is None:
        raise SystemExit("unknown order or not at paper broker")
    broker.simulate_fill(row[0], to_decimal(args.quantity), to_decimal(args.price), at=_now(args))
    state = _service(conn, cfg, broker, args).poll(args.order)
    save_state(broker, args.paper_state)
    print(f"order {args.order}: {state}")


def cmd_cancel(args):
    conn = _db(args)
    cfg = load_config(args.config)
    broker = _paper_broker(args, cfg, conn)
    r = _service(conn, cfg, broker, args).cancel(args.order)
    save_state(broker, args.paper_state)
    print(f"{r.state}: {r.message}")


def cmd_resolve_frozen(args):
    """After checking the broker yourself: --absent (order never reached the broker), or
    --broker-order-id (paper mode: read that order's real status from the paper broker)."""
    conn = _db(args)
    cfg = load_config(args.config)
    broker = _paper_broker(args, cfg, conn) if args.broker_order_id else WealthsimpleStub()
    svc = _service(conn, cfg, broker, args)
    if args.absent:
        state = svc.resolve_frozen(args.order, broker_has_order=False, actor="user:cli")
    elif args.broker_order_id:
        state = svc.resolve_frozen(args.order, broker_has_order=True, actor="user:cli",
                                   broker_status=broker.get_order(args.broker_order_id))
        save_state(broker, args.paper_state)
    else:
        raise SystemExit("specify --absent or --broker-order-id")
    print(f"{args.order}: {state}")


def cmd_record_fill(args):
    conn = _db(args)
    cfg = load_config(args.config)
    svc = _service(conn, cfg, WealthsimpleStub(), args)
    filled_at = datetime.fromisoformat(args.filled_at) if args.filled_at else _now(args)
    if filled_at.tzinfo is None:
        raise SystemExit("--filled-at must include a timezone offset")
    r = svc.record_manual_execution(args.proposal, quantity=to_decimal(args.quantity), price=to_decimal(args.price),
                                    fees=to_decimal(args.fees), filled_at=filled_at.astimezone(UTC), actor="user:cli",
                                    complete=not args.partial)
    print(f"{r.order_id}: {r.state} - {r.message}")


def cmd_kill_switch(args):
    conn = _db(args)
    live = set_kill_switch(conn, args.state == "on", "user:cli", _now(args))
    print(f"kill switch {args.state}. New submissions are {'BLOCKED' if args.state == 'on' else 'allowed by this switch'}.")
    if live:
        print("Orders that may still be live at the broker until a cancel is CONFIRMED:")
        for o in live:
            print(f"  {o}")


def cmd_status(args):
    conn = _db(args)
    ok, msg = audit.verify_chain(conn)
    rows = conn.execute("SELECT order_id, state, instrument_id, side, quantity, filled_quantity FROM orders "
                        "WHERE state NOT IN ('FILLED','CANCELLED','REJECTED','EXPIRED')").fetchall()
    _print({
        "kill_switch": conn.execute("SELECT value FROM system_state WHERE key='kill_switch'").fetchone()[0]
        if conn.execute("SELECT 1 FROM system_state WHERE key='kill_switch'").fetchone() else "off",
        "paused": is_paused(conn),
        "open_orders": [dict(r) for r in rows],
        "active_reservations": [dict(r) for r in conn.execute("SELECT order_id, kind, amount FROM reservations WHERE active=1")],
        "audit_chain": {"ok": ok, "detail": msg},
        "capabilities_wealthsimple": {k.value: v.value for k, v in WealthsimpleStub().capabilities().items()},
    })


def _tax_events(rows, cfg, account_types: dict[str, str], owners: dict[str, str]) -> list[TaxEvent]:
    out = []
    for r in rows:
        if r.kind not in ("BUY", "SELL", "ROC", "NCDIS", "SPLIT", "DIVIDEND"):
            continue
        inst = cfg.instruments.get(r.instrument_id) if r.instrument_id else None
        out.append(TaxEvent(
            txn_id=r.transaction_id, account_id=r.account_id,
            account_type=account_types.get(r.account_id, "UNKNOWN"), owner=owners.get(r.account_id, "SELF"),
            trade_date=date.fromisoformat(r.trade_date),
            settlement_date=date.fromisoformat(r.settlement_date) if r.settlement_date else None,
            kind=r.kind, acb_key=inst.acb_key if inst else (r.instrument_id or "?"), quantity=r.quantity,
            gross_amount=r.gross_amount, fees=r.fees, currency=r.currency, fx_rate_to_cad=r.fx_rate_to_cad))
    return out


def _kv(pairs: list[str]) -> dict[str, str]:
    return dict(p.split("=", 1) for p in pairs or [])


def cmd_tax_report(args):
    cfg = load_config(args.config)
    rows = read_activity_csv(args.activity, cfg.instruments)
    rep = compute(_tax_events(rows, cfg, _kv(args.account_type), _kv(args.owner)),
                  coverage_complete=args.coverage_complete)
    md = tax_report_md(rep)
    print(md)


def cmd_tax_reserve(args):
    """Monthly tax set-aside for a non-registered trading account (estimate; never moves money)."""
    from dataclasses import asdict

    from .tax_reserve import TaxProfile, estimate, record_monthly

    cfg = load_config(args.config)
    rows = read_activity_csv(args.activity, cfg.instruments)
    types = _kv(args.account_type) or {args.account: "NON_REGISTERED"}
    rep = compute(_tax_events(rows, cfg, types, {}), coverage_complete=args.coverage_complete)
    year_end = date.fromisoformat(f"{args.month}-01")
    ytd = sum((d.gain_cad for d in rep.dispositions if d.date.year == args.year and d.date <= _month_end(year_end)),
              Decimal(0))
    prov, rate, other, treat, floor = (args.province, args.provincial_rate, args.other_income, args.treatment,
                                       args.floor_rate)
    if args.profile:
        from .owner import load_owner_profile

        op = load_owner_profile(args.profile)
        prov, rate, other, treat, floor = (op.province, op.provincial_marginal_rate, op.other_income_estimate,
                                           op.tax_treatment, op.tax_floor_rate)
    if rate is None:
        raise SystemExit("give --provincial-rate or --profile")
    profile = TaxProfile(year=args.year, province=prov, other_income_estimate=to_decimal(other),
                         provincial_marginal_rate=to_decimal(rate), treatment=treat,
                         include_cpp=args.include_cpp, floor_rate=to_decimal(floor))
    if args.record:
        conn = _db(args)
        est, change = record_monthly(conn, args.account, profile, ytd, args.month, _now(args), "user:cli")
    else:
        est, change = estimate(profile, ytd), None
    out = {k: str(v) if isinstance(v, Decimal) else v for k, v in asdict(est).items()}
    if change is not None:
        out["change_this_month"] = str(change)
        out["action"] = (f"Earmarked {change} CAD more; move it to a separate savings account yourself if you prefer."
                         if change > 0 else "No additional set-aside needed this month.")
    out["incomplete"] = rep.incomplete_reasons
    _print(out)


def _month_end(first: date) -> date:
    nxt = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    return date.fromordinal(nxt.toordinal() - 1)


def cmd_activity_report(args):
    cfg = load_config(args.config)
    rows = read_activity_csv(args.activity, cfg.instruments)
    trades = [Trade(r.account_id, r.instrument_id, r.kind, date.fromisoformat(r.trade_date), r.quantity,
                    r.gross_amount * (r.fx_rate_to_cad or Decimal(1)))
              for r in rows if r.kind in ("BUY", "SELL")]
    end = date.fromisoformat(args.end) if args.end else max(t.trade_date for t in trades)
    start, end = last_12_months(end)
    mean = to_decimal(args.mean_value) if args.mean_value else None
    print(activity_report_md(build(trades, start=start, end=end, mean_value_cad=mean,
                                   round_trip_window_days=args.round_trip_days)))


def cmd_backtest(args):
    cfg = load_config(args.config)
    obs, fx = generate(date.fromisoformat(args.start), date.fromisoformat(args.end), seed=args.seed)
    from .marketdata import PriceBook

    bc = BacktestConfig(start=date.fromisoformat(args.start), end=date.fromisoformat(args.end),
                        initial_cash=to_decimal(args.initial_cash), monthly_contribution=to_decimal(args.monthly))
    results = compare(cfg=bc, policy=cfg.policy, instruments=cfg.instruments, observations=obs,
                      prices=PriceBook(obs, fx), costs=cfg.costs)
    print("SYNTHETIC DATA - demonstrates mechanics only; not evidence of future performance.")
    cols = ["strategy", "end_value", "twr_annualised", "mwr_annualised", "max_drawdown_twr", "volatility_annualised",
            "trades", "unfilled_or_partial_orders", "turnover_annualised", "total_costs_cad", "avg_cash_weight",
            "max_single_weight", "constraint_breach_days"]
    print("| " + " | ".join(cols) + " |")
    print("|" + "---|" * len(cols))
    for r in results:
        print("| " + " | ".join(f"{r[c]:.4f}" if isinstance(r[c], float) else str(r[c]) for c in cols) + " |")


def cmd_agents_demo(args):
    """Five-agent paper simulation on SYNTHETIC data."""
    from .agents.demo import build_and_run, report_md
    from .schemas import AccountType

    kw = dict(account_type=AccountType(args.account_type), other_income=to_decimal(args.other_income),
              provincial_rate=to_decimal(args.provincial_rate), daily_loss_limit=None, province=None)
    if args.profile:
        from .owner import load_owner_profile

        op = load_owner_profile(args.profile)
        kw.update(account_type=AccountType(op.account_type), other_income=op.other_income_estimate,
                  provincial_rate=op.provincial_marginal_rate, daily_loss_limit=op.daily_loss_limit,
                  daily_loss_fraction=op.daily_loss_fraction, monthly_loss_fraction=op.monthly_loss_fraction,
                  province=op.province)
    r = build_and_run(start=date.fromisoformat(args.history_start), end=date.fromisoformat(args.end),
                      trade_from=date.fromisoformat(args.trade_from), capital=to_decimal(args.capital),
                      planted_edge=args.planted_edge, **kw)
    md = report_md(r, title=f"Multi-agent paper simulation (capital {args.capital} CAD"
                            f"{', planted test trend' if args.planted_edge else ''})")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(md, encoding="utf-8")
        with open(Path(args.out).with_suffix(".log.jsonl"), "w", encoding="utf-8") as fh:
            for m in r.log:
                fh.write(json.dumps(m, default=str) + "\n")
    print(md)


def cmd_milestones(args):
    """Check account-value milestones; prints notifications (and records them) when one is crossed."""
    from .milestones import check, load_plan

    plan = load_plan(args.profile)
    conn = _db(args)
    alerts = check(conn, args.account, plan, equity=to_decimal(args.equity), net_deposits=to_decimal(args.deposits),
                   now=_now(args), actor="user:cli")
    _print({"notify": [a.message for a in alerts], "kinds": [a.kind for a in alerts],
            "next": next((f"{m.threshold} CAD -> {m.model}" for m in plan.milestones
                          if to_decimal(args.equity) < m.threshold), "all milestones reached")})


def cmd_learning_loop(args):
    """Post-mortems + challengers in shadow on SYNTHETIC data (steps 2-3 of the learning loop)."""
    from .agents.demo import learning_loop
    from .scorecard import load_criteria

    kw = {}
    if args.profile:
        from .owner import load_owner_profile

        op = load_owner_profile(args.profile)
        kw = dict(daily_loss_limit=op.daily_loss_limit, daily_loss_fraction=op.daily_loss_fraction,
                  monthly_loss_fraction=op.monthly_loss_fraction, province=op.province,
                  provincial_rate=op.provincial_marginal_rate, other_income=op.other_income_estimate)
    from .agents.challengers import ProposalRejected, validate_external
    from .agents.demo import CHAMPION_PARAMS

    extra = []
    for prop in args.propose or []:
        k, v = prop.split("=", 1)
        try:
            extra.append(validate_external({"param": k, "value": float(v), "rationale": "owner/external proposal"},
                                           CHAMPION_PARAMS, "external"))
        except (ProposalRejected, ValueError) as exc:
            raise SystemExit(f"proposal {prop!r} rejected: {exc}")
    md = learning_loop(start=date.fromisoformat(args.history_start), end=date.fromisoformat(args.end),
                       trade_from=date.fromisoformat(args.trade_from), capital=to_decimal(args.capital),
                       planted_edge=args.planted_edge,
                       criteria=load_criteria(args.profile) if args.profile else None, extra_specs=extra, **kw)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(md, encoding="utf-8")
    print(md)


def cmd_backup(args):
    conn = _db(args)
    Path(args.dest).parent.mkdir(parents=True, exist_ok=True)
    backup(conn, args.dest)
    print(f"backup written to {args.dest}")


def cmd_verify_backup(args):
    with tempfile.TemporaryDirectory() as td:
        restored = Path(td) / "restored.db"
        src = connect(args.file)
        backup(src, restored)
        src.close()
        conn = connect(restored)
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        ok, msg = audit.verify_chain(conn)
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("orders", "fills", "proposals", "approvals", "audit_events", "portfolio_snapshots")}
        conn.close()
    _print({"integrity_check": integrity, "audit_chain_ok": ok, "audit": msg, "row_counts": counts})
    if integrity != "ok" or not ok:
        sys.exit(1)


def cmd_verify_audit(args):
    ok, msg = audit.verify_chain(_db(args))
    print(msg)
    sys.exit(0 if ok else 1)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="invest-agent", description=__doc__.split("\n")[0])
    p.add_argument("--db", default=DEFAULT_DB)
    p.add_argument("--now", help="override current time (ISO-8601 with offset), for replay/testing")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, **kw):
        sp = sub.add_parser(name, **kw)
        sp.set_defaults(fn=fn)
        return sp

    add("init", cmd_init, help="create/migrate the database")
    s = add("register", cmd_register, help="register account, instruments and policy")
    s.add_argument("--config", required=True)
    s = add("generate-sample-data", cmd_generate_sample_data, help="write SYNTHETIC prices/FX")
    s.add_argument("--out-dir", default="var/sample-data")
    s.add_argument("--start", default="2026-01-01")
    s.add_argument("--end", default="2026-10-22")
    s.add_argument("--seed", type=int, default=7)
    s = add("load-prices", cmd_load_prices, help="load prices (CSV or Parquet) and FX CSV")
    s.add_argument("--prices", required=True)
    s.add_argument("--fx")
    s = add("import-holdings", cmd_import_holdings, help="import a holdings export and reconcile")
    s.add_argument("--config", required=True)
    s.add_argument("--file", required=True)
    s.add_argument("--as-of", required=True)
    s = add("accept-snapshot", cmd_accept_snapshot, help="accept a mismatched snapshot (audited)")
    s.add_argument("--snapshot", required=True)
    s.add_argument("--note", required=True)
    s = add("review", cmd_review, help="run the scheduled review and write the proposal report")
    s.add_argument("--config", required=True)
    s.add_argument("--report-dir", default="reports")
    s.add_argument("--force-new-run", action="store_true")
    s = add("approve", cmd_approve, help="approve a proposal by id and hash")
    s.add_argument("--config", required=True)
    s.add_argument("--proposal", required=True)
    s.add_argument("--hash", required=True)
    s.add_argument("--approver", required=True)
    s = add("revoke", cmd_revoke, help="revoke an approval")
    s.add_argument("--approval", required=True)
    for name, fn, extra in [("paper-submit", cmd_paper_submit, ["--proposal"]),
                            ("paper-fill", cmd_paper_fill, ["--order", "--quantity", "--price"]),
                            ("cancel", cmd_cancel, ["--order"])]:
        s = add(name, fn, help=f"{name} (PAPER mode only)")
        s.add_argument("--config", required=True)
        s.add_argument("--paper-state", default=DEFAULT_PAPER)
        for e in extra:
            s.add_argument(e, required=True)
    s = add("record-fill", cmd_record_fill, help="record an order YOU entered manually at the broker")
    s.add_argument("--config", required=True)
    s.add_argument("--proposal", required=True)
    s.add_argument("--quantity", required=True)
    s.add_argument("--price", required=True)
    s.add_argument("--fees", default="0")
    s.add_argument("--filled-at")
    s.add_argument("--partial", action="store_true")
    s = add("resolve-frozen", cmd_resolve_frozen, help="resolve a FROZEN_FOR_REVIEW order after checking the broker")
    s.add_argument("--config", required=True)
    s.add_argument("--order", required=True)
    s.add_argument("--absent", action="store_true")
    s.add_argument("--broker-order-id")
    s.add_argument("--paper-state", default=DEFAULT_PAPER)
    s = add("kill-switch", cmd_kill_switch, help="block (on) or allow (off) new submissions")
    s.add_argument("state", choices=["on", "off"])
    add("status", cmd_status, help="show switches, open orders, reservations, audit chain")
    s = add("tax-report", cmd_tax_report, help="ACB / superficial-loss records (estimate for professional review)")
    s.add_argument("--config", required=True)
    s.add_argument("--activity", required=True)
    s.add_argument("--account-type", action="append", metavar="ACCOUNT=TYPE")
    s.add_argument("--owner", action="append", metavar="ACCOUNT=OWNER")
    s.add_argument("--coverage-complete", action="store_true",
                   help="assert ALL your and affiliated persons' accounts are included")
    s = add("tax-reserve", cmd_tax_reserve, help="monthly tax set-aside estimate for a non-registered trading account")
    s.add_argument("--config", required=True)
    s.add_argument("--activity", required=True)
    s.add_argument("--account", required=True, help="internal id of the non-registered trading account")
    s.add_argument("--account-type", action="append", metavar="ACCOUNT=TYPE")
    s.add_argument("--year", type=int, required=True)
    s.add_argument("--month", required=True, help="YYYY-MM being closed")
    s.add_argument("--province", help="two-letter code, e.g. ON, QC")
    s.add_argument("--provincial-rate", help="your provincial marginal rate assumption, e.g. 0.0505")
    s.add_argument("--profile", help="owner profile TOML (province, rate, income, treatment, floor)")
    s.add_argument("--other-income", default="0", help="expected other taxable income this year (CAD)")
    s.add_argument("--treatment", choices=["BUSINESS", "CAPITAL"], default="BUSINESS")
    s.add_argument("--include-cpp", action="store_true")
    s.add_argument("--floor-rate", default="0.25", help="your conservative minimum set-aside fraction")
    s.add_argument("--coverage-complete", action="store_true")
    s.add_argument("--record", action="store_true", help="persist the reserve so strategies cannot spend it")
    s = add("activity-report", cmd_activity_report, help="factual 12-month activity statistics")
    s.add_argument("--config", required=True)
    s.add_argument("--activity", required=True)
    s.add_argument("--end")
    s.add_argument("--mean-value")
    s.add_argument("--round-trip-days", type=int, default=30)
    s = add("backtest", cmd_backtest, help="compare strategies on SYNTHETIC data")
    s.add_argument("--config", required=True)
    s.add_argument("--start", default="2016-01-04")
    s.add_argument("--end", default="2025-12-31")
    s.add_argument("--seed", type=int, default=3)
    s.add_argument("--initial-cash", default="50000")
    s.add_argument("--monthly", default="500")
    s = add("agents-demo", cmd_agents_demo, help="five-agent paper simulation with profit detection (SYNTHETIC)")
    s.add_argument("--capital", default="50")
    s.add_argument("--history-start", default="2022-01-03")
    s.add_argument("--trade-from", default="2024-01-02")
    s.add_argument("--end", default="2026-10-22")
    s.add_argument("--planted-edge", action="store_true", help="add a synthetic trending instrument to test detection")
    s.add_argument("--account-type", default="NON_REGISTERED", choices=["NON_REGISTERED", "TFSA"])
    s.add_argument("--other-income", default="5000")
    s.add_argument("--provincial-rate", default="0.0505")
    s.add_argument("--out", help="write the Markdown report (and a .log.jsonl message log) here")
    s.add_argument("--profile", help="owner profile TOML (e.g. config/owner-profile.toml); overrides the flags above")
    s = add("milestones", cmd_milestones, help="check account-value milestones and print notifications")
    s.add_argument("--profile", default="config/owner-profile.toml")
    s.add_argument("--account", default="webull-cash")
    s.add_argument("--equity", required=True, help="current account equity, CAD")
    s.add_argument("--deposits", default="0", help="your net deposits to date, CAD")
    s = add("learning-loop", cmd_learning_loop, help="post-mortems + shadow challengers (SYNTHETIC)")
    s.add_argument("--capital", default="300")
    s.add_argument("--history-start", default="2022-01-03")
    s.add_argument("--trade-from", default="2024-01-02")
    s.add_argument("--end", default="2026-10-22")
    s.add_argument("--planted-edge", action="store_true")
    s.add_argument("--profile", default="config/owner-profile.toml")
    s.add_argument("--out")
    s.add_argument("--propose", action="append", metavar="PARAM=VALUE",
                   help="extra challenger from you or an external optimiser (validated against an allow-list)")
    s = add("backup", cmd_backup, help="online backup of the database")
    s.add_argument("--dest", required=True)
    s = add("verify-backup", cmd_verify_backup, help="restore a backup to a temp dir and verify it")
    s.add_argument("--file", required=True)
    add("verify-audit", cmd_verify_audit, help="verify the audit hash chain")
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()

