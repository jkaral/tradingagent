"""The daily paper-trading cycle. Run once per weekday after 18:30 Toronto time.

    1  data       download a new end-of-day snapshot (hashed), or reuse the latest with --offline
    2  decide     replay every variant from the paper start date to today's close: decisions only from
                  data known at each decision (clock guard), so the book is reproducible from the data
    3  check      clock-guard violations must be 0; a truncate+scramble proof on the previous session
                  must show identical decisions; data must be fresh. Any failure stops the mirror.
    4  learn      calibration (dated), drift alarm, expectancy intervals, champion/challenger table,
                  meta-labeling evaluation. Nothing is applied to the champion automatically.
    5  mirror     (optional) place the mirror variant's US orders in the Webull SANDBOX, after
                  reconciling yesterday's orders, so model fills can be compared with broker fills
    6  report     var/paper/reports/<date>.md and journal/<date>.json

The internal paper book is the replay itself; there is no hidden state to corrupt. The Webull sandbox is
a separate, real execution check.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path

from ..agents import realsim as rs
from ..agents.demo import max_drawdown
from ..agents.tradeplan import PlanRules, calibration, trade_metrics
from . import learning as L
from .fetch import decision_cutoff, fetch_snapshot, latest_snapshot, verify_snapshot
from .mirror import model_fill_prices, plan_mirror
from .variants import VARIANTS, by_name

# Every challenger ever tried (retired ones too); sets the Bonferroni count in the challenger gate.
TRIALS_REGISTRY = Path(__file__).resolve().parents[3] / "learning" / "trials.jsonl"

PRIOR = Path("config/learning-prior.json")


@dataclass
class PaperConfig:
    start_date: date
    capital: Decimal
    symbols: list[str]
    benchmark: str = "VFV.TO"
    owner_profile: str = "config/owner-profile.toml"
    root: str = "var/paper"
    daily_proof: bool = True
    variants: list[str] = field(default_factory=lambda: [v.name for v in VARIANTS])
    # Webull sandbox mirror
    mirror_enabled: bool = False
    mirror_variant: str = "lab"
    webull_account_id: str = ""
    webull_account_param: str = "account_id"
    webull_fields_confirmed: bool = False
    max_order_usd: Decimal = Decimal("10000")
    # Order tickets for entry through the Claude-Webull connector (you confirm every order in the app)
    tickets_enabled: bool = True
    tickets_variant: str = "lab"
    tickets_account: str = "Webull PAPER account (only if your Claude connector shows it)"
    # Alpaca paper mirror: autonomous orders for US symbols (keys from the keychain, or GitHub secrets in CI)
    alpaca_enabled: bool = False
    alpaca_variant: str = "lab"
    alpaca_max_order_usd: Decimal = Decimal("10000")


def load_config(path: str | Path) -> PaperConfig:
    j = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    w = j.get("webull", {})
    t = j.get("tickets", {})
    a = j.get("alpaca", {})
    return PaperConfig(
        start_date=date.fromisoformat(j["start_date"]), capital=Decimal(j["capital"]), symbols=list(j["symbols"]),
        benchmark=j.get("benchmark", "VFV.TO"), owner_profile=j.get("owner_profile", "config/owner-profile.toml"),
        root=j.get("root", "var/paper"), daily_proof=bool(j.get("daily_proof", True)),
        variants=list(j.get("variants", [v.name for v in VARIANTS])),
        mirror_enabled=bool(w.get("mirror_enabled", False)), mirror_variant=w.get("mirror_variant", "lab"),
        webull_account_id=str(w.get("account_id", "")), webull_account_param=w.get("account_param", "account_id"),
        webull_fields_confirmed=bool(w.get("fields_confirmed", False)),
        max_order_usd=Decimal(str(w.get("max_order_usd", "10000"))),
        tickets_enabled=bool(t.get("enabled", True)), tickets_variant=t.get("variant", "lab"),
        tickets_account=t.get("account", PaperConfig.tickets_account),
        alpaca_enabled=bool(a.get("enabled", False)), alpaca_variant=a.get("variant", "lab"),
        alpaca_max_order_usd=Decimal(str(a.get("max_order_usd", "10000"))))


def kill_switch_on(root: Path) -> bool:
    """A KILL file in the state folder, or the repository variable PAPER_KILL=1 in the cloud."""
    import os

    return (root / "KILL").exists() or os.environ.get("IA_KILL", "").strip() in ("1", "true", "on")


def _profile(cfg: PaperConfig) -> dict:
    from ..owner import load_owner_profile

    try:
        op = load_owner_profile(cfg.owner_profile)
    except FileNotFoundError:
        return {}
    return {"daily_loss_limit": op.daily_loss_limit, "daily_loss_fraction": op.daily_loss_fraction,
            "monthly_loss_fraction": op.monthly_loss_fraction, "province": op.province,
            "other_income_estimate": op.other_income_estimate, "provincial_marginal_rate": op.provincial_marginal_rate}


class Locked(RuntimeError):
    pass


def run_day(cfg: PaperConfig, *, now: datetime | None = None, offline: bool = False, fetcher=fetch_snapshot,
            broker_factory=None, alpaca_factory=None) -> dict:
    now = now or datetime.now(UTC)
    root = Path(cfg.root)
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as e:
        raise Locked(f"{lock} exists: another run is in progress (delete it if a run crashed)") from e
    try:
        return _run(cfg, root, now, offline, fetcher, broker_factory, alpaca_factory)
    finally:
        lock.unlink(missing_ok=True)


def _run(cfg, root, now, offline, fetcher, broker_factory, alpaca_factory=None) -> dict:
    attention: list[str] = []
    # 1 data -----------------------------------------------------------------
    snap = latest_snapshot(root / "data") if offline else fetcher(cfg.symbols, root / "data", now=now)
    if snap is None:
        raise FileNotFoundError("no data snapshot yet: run without --offline first")
    verify_snapshot(snap)
    cutoff = decision_cutoff(now)
    world, days = rs.load_world(snap, cfg.symbols, cutoff=cutoff, benchmark=cfg.benchmark)
    cutoff = max(d for d in days if d <= cutoff)
    snap_hash = rs.snapshot_hash(world, cutoff)
    summary = {"decision_day": str(cutoff), "run_at": now.isoformat(), "snapshot": snap.name, "snapshot_sha256": snap_hash,
               "attention": attention}
    if cutoff < cfg.start_date:
        summary["status"] = f"WAITING: paper trading starts {cfg.start_date}; latest complete session is {cutoff}"
        _write(root, cutoff, summary, _report(summary))
        return summary
    eod = datetime.combine(cutoff, time(23, 59), rs.TOR)
    stale = [s for s in cfg.symbols if (world.prices.latest(s, eod) is None
                                        or world.prices.latest(s, eod).observed_at.astimezone(rs.TOR).date() < cutoff)]
    if stale:
        attention.append(f"no bar on {cutoff} for {stale} (holiday on that exchange, or stale data)")
    # 2 decide ---------------------------------------------------------------
    window = rs.window(days, cfg.start_date, cutoff)
    profile = _profile(cfg)
    base = PlanRules(single_stocks=rs.single_stocks(snap, cfg.symbols))
    hist_path = root / "learning" / "calibration_history.jsonl"
    history = L.read_history(hist_path)
    if not history and PRIOR.exists():
        prior_obs = L.load_prior(PRIOR)
        L.append_history(hist_path, date.fromisoformat(json.loads(PRIOR.read_text())["learned_on"]),
                         L.Calibrator().fit(prior_obs), len(prior_obs))
        history = L.read_history(hist_path)
    results = {}
    for name in cfg.variants:
        v = by_name(name)
        results[name] = rs.run(world, window, capital=cfg.capital, profile=profile, open_gate=v.open_gate,
                               council=v.council, plan_rules=v.plan_rules(base), rules=list(v.rules) if v.rules else None,
                               fx_fee_bps=v.fx_fee_bps, calibration_history=history if v.calibrated else None)
    # 3 check ----------------------------------------------------------------
    checks = {"clock_guard_violations": len(world.prices.violations)}
    sessions = [d for d in window if d <= cutoff]
    if cfg.daily_proof and len(sessions) >= 2:
        mv = by_name(cfg.mirror_variant)
        proofs = rs.prove_no_lookahead(world, window, [sessions[-2]], capital=cfg.capital, profile=profile,
                                       open_gate=mv.open_gate, plan_rules=mv.plan_rules(base))
        checks["proof"] = [{"cut": str(p.cut), "variant": p.mode, "messages": p.decisions_compared,
                            "identical": p.identical and p.equity_identical} for p in proofs]
    checks["ok"] = checks["clock_guard_violations"] == 0 and all(p["identical"] for p in checks.get("proof", []))
    if not checks["ok"]:
        attention.append("LEAKAGE CHECK FAILED: the mirror is stopped; do not trust today's decisions")
    summary["checks"] = checks
    # 4 learn ----------------------------------------------------------------
    lab = results.get("lab")
    completed = [o for o in (lab.plan_outcomes if lab else []) if o.reason not in ("OPEN_AT_END", "RULE_EXIT")]
    obs = (L.load_prior(PRIOR) if PRIOR.exists() else []) + [(o.p_target, o.hit_target) for o in completed]
    table = L.Calibrator().fit(obs)
    if not history or history[-1][0] < cutoff:
        L.append_history(hist_path, cutoff, table, len(obs))
    bench = world.benchmark
    variants = {}
    for name, r in results.items():
        closed = [o for o in r.plan_outcomes if o.reason != "OPEN_AT_END"]
        bd = [d for d, _ in r.equity_curve if d in bench]
        variants[name] = {"role": by_name(name).role, "rationale": by_name(name).rationale,
                          "equity": float(r.end_equity), "return": float(r.end_equity / r.start_cash - 1),
                          "vfv_total_return": float(bench[bd[-1]] / bench[bd[0]] - 1) if len(bd) > 1 else None,
                          "max_drawdown": max_drawdown(r.equity_curve), **trade_metrics(r.plan_outcomes),
                          "expectancy_interval": L.bootstrap_expectancy([o.realized_r for o in closed]),
                          "gate_rejections": r.plan_rejections, "paused_days": r.paused_days,
                          "dividends": float(r.dividends), "fees": float(r.fees),
                          "orders_next_session": _orders(r, cutoff)}
    summary["variants"] = variants
    summary["learning"] = {
        "calibration_table": table, "calibration_observations": len(obs),
        "calibration_check_lab": calibration(lab.plan_outcomes) if lab else None,
        "drift_lab": L.cusum(completed),
        "meta_labeling": L.MetaLabeler().evaluate(lab.plan_outcomes if lab else []),
        "challengers_vs_lab": L.compare_variants({k: r.equity_curve for k, r in results.items()},
                                                 {k: len([o for o in r.plan_outcomes if o.reason != "OPEN_AT_END"])
                                                  for k, r in results.items()}, bench,
                                                 n_tried=L.trials_tried(TRIALS_REGISTRY)),
    }
    if summary["learning"]["drift_lab"]["alarm"]:
        attention.append("DRIFT ALARM: lab plans keep underperforming their own estimates; review before any change")
    for row in summary["learning"]["challengers_vs_lab"]:
        if row["decision"] == "PROMOTION_CANDIDATE":
            attention.append(f"PROMOTION CANDIDATE: {row['variant']} (needs your approval as a new version)")
    # 5 mirror ---------------------------------------------------------------
    summary["mirror"] = _mirror(cfg, root, cutoff, world, results, checks, attention, broker_factory)
    summary["alpaca"] = _alpaca(cfg, root, cutoff, world, results, checks, attention, alpaca_factory)
    if cfg.tickets_enabled and cfg.tickets_variant in results:
        summary["ticket"] = write_ticket(root, cutoff, cfg, world, results[cfg.tickets_variant], checks["ok"], snap_hash)
        if not checks["ok"]:
            attention.append("ticket marked DO NOT ENTER because a check failed")
    summary["status"] = "OK" if checks["ok"] else "CHECK_FAILED"
    _write(root, cutoff, summary, _report(summary))
    return summary


def _orders(r, day: date) -> list[dict]:
    from .mirror import next_session_orders

    return [{k: str(v) for k, v in o.items() if k in ("instrument_id", "side", "quantity", "limit_price")}
            for o in next_session_orders(r.log, day)]


def _mirror(cfg, root, cutoff, world, results, checks, attention, broker_factory) -> dict:
    if not cfg.mirror_enabled:
        return {"status": "OFF", "note": "set [webull] mirror_enabled = true in config/paper.toml after `webull check`"}
    if kill_switch_on(root):
        attention.append("kill switch is on: no sandbox orders placed")
        return {"status": "KILL_SWITCH"}
    if not checks["ok"]:
        return {"status": "STOPPED_BY_CHECKS"}
    if not cfg.webull_fields_confirmed or not cfg.webull_account_id:
        attention.append("Webull mirror enabled but account_id / fields_confirmed not set (run `webull check`)")
        return {"status": "NOT_CONFIGURED"}
    from ..broker.webull import FieldMap, extract_order, extract_positions

    client = (broker_factory or _default_client)(cfg, root)
    fm = FieldMap(confirmed=True)
    acct = cfg.webull_account_id
    us = {s for s in cfg.symbols if world.currencies.get(s) == "USD"}
    rate = rs._rate_on_or_before(world.fx, cutoff)
    out = {"status": "OK", "account": acct[-4:].rjust(len(acct), "*"), "usdcad": str(rate)}
    # reconcile the previous session's orders
    prev = sorted(p for p in (root / "journal").glob("*.json") if p.stem < str(cutoff))
    gap_rows = []
    if prev:
        pj = json.loads(prev[-1].read_text(encoding="utf-8"))
        model_px = model_fill_prices(results[cfg.mirror_variant].log, cutoff, rate)
        for o in pj.get("mirror", {}).get("placed", []):
            view = extract_order(client.order(acct, o["client_order_id"]), fm, o["client_order_id"])
            filled = bool(view and view.filled_qty and view.filled_qty > 0)
            gap_rows.append({"client_order_id": o["client_order_id"], "symbol": o["symbol"], "side": o["side"],
                             "status": view.status if view else "NOT_FOUND", "filled": filled,
                             "broker_px": float(view.avg_price) if view and view.avg_price else None,
                             "model_px": float(model_px[(o["symbol"], o["side"])]) if (o["symbol"], o["side"]) in model_px else None})
    out["reconciled"] = gap_rows
    out["execution_gap"] = L.execution_gap(gap_rows)
    positions = extract_positions(client.positions(acct), fm)
    eod = datetime.combine(cutoff, time(23, 59), rs.TOR)
    last_close = {s: world.prices.latest(s, eod).close for s in us if world.prices.latest(s, eod)}
    mp = plan_mirror(results[cfg.mirror_variant].log, cutoff, us, positions, rate, last_close,
                     max_order_usd=cfg.max_order_usd)
    placed = []
    for o in mp.orders:
        if extract_order(client.order(acct, o.client_order_id), fm, o.client_order_id) is not None:
            placed.append(asdict(o) | {"result": "ALREADY_PLACED"})
            continue
        resp = client.place_limit(acct, client_order_id=o.client_order_id, symbol=o.symbol, side=o.side,
                                  quantity=o.quantity, limit_price=o.limit_usd)
        placed.append(asdict(o) | {"result": "PLACED", "response": resp})
    out |= {"targets": mp.targets, "broker_positions": mp.broker, "placed": json.loads(json.dumps(placed, default=str)),
            "skipped": mp.skipped}
    return out


def _alpaca(cfg, root, cutoff, world, results, checks, attention, factory) -> dict:
    """Autonomous paper orders for the US symbols of one variant, via Alpaca's paper API. Same design as
    the Webull mirror: reconcile yesterday, place only the difference, deterministic ids, never twice."""
    if not cfg.alpaca_enabled:
        return {"status": "OFF"}
    if kill_switch_on(root):
        attention.append("kill switch is on: no Alpaca paper orders placed")
        return {"status": "KILL_SWITCH"}
    if not checks["ok"]:
        return {"status": "STOPPED_BY_CHECKS"}
    if cfg.alpaca_variant not in results:
        return {"status": f"VARIANT_NOT_RUN: {cfg.alpaca_variant}"}
    from .. import secretstore
    from ..broker.alpaca import AlpacaError, AlpacaPaper, order_view

    try:
        client = factory(cfg, root) if factory else AlpacaPaper(
            secretstore.get("alpaca.paper.key_id"), secretstore.get("alpaca.paper.secret_key"),
            raw_dir=root / "alpaca-raw")
        acct = client.account()
    except secretstore.SecretMissing as e:
        attention.append(f"Alpaca paper keys not set: {e}")
        return {"status": "NO_KEYS"}
    except AlpacaError as e:
        attention.append(f"Alpaca paper account check failed ({e}); no orders placed")
        return {"status": "ACCOUNT_ERROR", "error": str(e)}
    if acct.get("trading_blocked") or acct.get("account_blocked"):
        attention.append("Alpaca paper account is blocked; no orders placed")
        return {"status": "ACCOUNT_BLOCKED"}
    log = results[cfg.alpaca_variant].log
    us = {s for s in cfg.symbols if world.currencies.get(s) == "USD"}
    rate = rs._rate_on_or_before(world.fx, cutoff)
    out = {"status": "OK", "variant": cfg.alpaca_variant, "usdcad": str(rate),
           "account_status": acct.get("status"), "paper_equity_usd": acct.get("equity")}
    prev = sorted(p for p in (root / "journal").glob("*.json") if p.stem < str(cutoff))
    rows = []
    if prev:
        model_px = model_fill_prices(log, cutoff, rate)
        for o in json.loads(prev[-1].read_text(encoding="utf-8")).get("alpaca", {}).get("placed", []):
            v = order_view(client.order_by_client_id(o["client_order_id"]))
            rows.append({"client_order_id": o["client_order_id"], "symbol": o["symbol"], "side": o["side"],
                         "status": v["status"] if v else "NOT_FOUND", "filled": bool(v and v["filled_qty"] > 0),
                         "broker_px": float(v["avg_price"]) if v and v["avg_price"] else None,
                         "model_px": float(model_px[(o["symbol"], o["side"])]) if (o["symbol"], o["side"]) in model_px else None})
    out["reconciled"], out["execution_gap"] = rows, L.execution_gap(rows)
    eod = datetime.combine(cutoff, time(23, 59), rs.TOR)
    last_close = {s: world.prices.latest(s, eod).close for s in us if world.prices.latest(s, eod)}
    positions = {s: q for s, q in client.positions().items() if s in us}
    mp = plan_mirror(log, cutoff, us, positions, rate, last_close, max_order_usd=cfg.alpaca_max_order_usd)
    placed = []
    for o in mp.orders:
        if client.order_by_client_id(o.client_order_id):
            placed.append(asdict(o) | {"result": "ALREADY_PLACED"})
            continue
        try:
            r = client.place_limit(client_order_id=o.client_order_id, symbol=o.symbol, side=o.side,
                                   quantity=o.quantity, limit_price=o.limit_usd)
            placed.append(asdict(o) | {"result": "PLACED", "broker_status": r.get("status"), "broker_id": r.get("id")})
        except AlpacaError as e:
            attention.append(f"Alpaca rejected {o.side} {o.quantity} {o.symbol}: {e}")
            placed.append(asdict(o) | {"result": "REJECTED", "error": str(e)})
    out |= {"targets": mp.targets, "broker_positions": {k: str(v) for k, v in positions.items()},
            "placed": json.loads(json.dumps(placed, default=str)), "skipped": mp.skipped}
    return out


def _listing(symbol: str) -> tuple[str, str]:
    return (symbol[:-3], "TSX") if symbol.endswith(".TO") else (symbol, "US")


def write_ticket(root: Path, day: date, cfg: PaperConfig, world, result, checks_ok: bool, snap_hash: str) -> dict:
    """The next session's orders, in each listing's own currency, for entry through the Claude-Webull
    connector. The connected Claude only transcribes these; you confirm each one in the Webull app."""
    import hashlib

    from decimal import ROUND_DOWN, ROUND_UP

    from .mirror import holdings_from_log, next_session_orders

    rate = rs._rate_on_or_before(world.fx, day)
    orders, expected = [], dict(holdings_from_log(result.log))
    for o in next_session_orders(result.log, day):
        sym, venue = _listing(o["instrument_id"])
        cad, q = Decimal(str(o["limit_price"])), int(Decimal(str(o["quantity"])))
        usd = world.currencies.get(o["instrument_id"]) == "USD"
        px = (cad / rate).quantize(Decimal("0.01"), rounding=ROUND_DOWN if o["side"] == "BUY" else ROUND_UP) if usd else cad
        orders.append({"symbol": sym, "exchange": venue, "side": o["side"], "quantity": q, "order_type": "LIMIT",
                       "limit_price": str(px), "currency": "USD" if usd else "CAD", "time_in_force": "DAY"})
        expected[o["instrument_id"]] = expected.get(o["instrument_id"], 0) + (q if o["side"] == "BUY" else -q)
    exp = {f"{_listing(k)[0]} ({_listing(k)[1]})": v for k, v in sorted(expected.items()) if v}
    body = json.dumps({"day": str(day), "book": cfg.tickets_variant, "orders": orders, "expected": exp}, sort_keys=True)
    th = hashlib.sha256(body.encode()).hexdigest()[:12]
    status = "ENTER" if checks_ok else "DO NOT ENTER (a check failed; see the report)"
    lines = [f"# Order ticket for the session after {day}", "",
             f"- Status: **{status}**", f"- Book: `{cfg.tickets_variant}` (paper; no proven edge)",
             f"- Account: {cfg.tickets_account}", f"- Ticket hash: `{th}` · data `{snap_hash[:12]}`", ""]
    if orders:
        lines += ["| # | Symbol | Exchange | Side | Quantity | Type | Limit | Currency | Time in force |",
                  "|---:|---|---|---|---:|---|---:|---|---|"]
        lines += [f"| {i} | {o['symbol']} | {o['exchange']} | {o['side']} | {o['quantity']} | LIMIT | {o['limit_price']} | "
                  f"{o['currency']} | DAY |" for i, o in enumerate(orders, 1)]
    else:
        lines.append("**No orders.** Nothing to enter for the next session.")
    lines += ["", "Expected positions after these orders fill: " + (", ".join(f"{k} {v}" for k, v in exp.items()) or "none"), ""]
    if orders and checks_ok:
        lines += ["## Paste this into your Claude conversation that has the Webull connector", "", "```",
                  f"Enter pre-approved paper-trading ticket {th}. Rules: stage ONLY the orders below, exactly as written",
                  "(symbol, exchange, side, quantity, LIMIT price, DAY). Do not add, remove, resize or change any order, and",
                  f"give no trading opinions. Use this account only: {cfg.tickets_account}. If that account is not available,",
                  "stop and tell me. First read my positions in that account and list any differences from the expected",
                  "positions, but do not act on them. Then stage each order for my confirmation in the Webull app.",
                  *[f"{i}. {o['side']} {o['quantity']} {o['symbol']} ({o['exchange']}) LIMIT {o['limit_price']} {o['currency']} DAY"
                    for i, o in enumerate(orders, 1)],
                  "Expected positions after fills: " + (", ".join(f"{k} {v}" for k, v in exp.items()) or "none"), "```", "",
                  "Before you confirm each order in the app, check the symbol, side, quantity, limit and account against this table."]
    (root / "tickets").mkdir(parents=True, exist_ok=True)
    md = "\n".join(lines) + "\n"
    (root / "tickets" / f"{day}.md").write_text(md, encoding="utf-8")
    (root / "tickets" / "latest.md").write_text(md, encoding="utf-8")
    return {"hash": th, "status": status, "orders": orders, "expected_positions": exp}


def _default_client(cfg, root):
    from .. import secretstore
    from ..broker.webull import WebullSandbox

    return WebullSandbox(secretstore.get("webull.sandbox.app_key"), secretstore.get("webull.sandbox.app_secret"),
                         account_param=cfg.webull_account_param, raw_dir=root / "webull-raw")


def _write(root: Path, day: date, summary: dict, report: str) -> None:
    for sub in ("journal", "reports"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    (root / "journal" / f"{day}.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    (root / "reports" / f"{day}.md").write_text(report, encoding="utf-8")
    (root / "reports" / "latest.md").write_text(report, encoding="utf-8")


def _pct(x):
    return "–" if x is None else f"{x * 100:+.2f}%"


def _report(s: dict) -> str:
    lines = [f"# Paper trading report: {s['decision_day']}", "",
             f"Run {s['run_at']} · data snapshot `{s['snapshot']}` · SHA-256 `{s['snapshot_sha256'][:16]}…`", ""]
    if s.get("status", "").startswith("WAITING"):
        return "\n".join(lines + [s["status"], ""])
    lines += ["## Needs your attention", ""] + ([f"- {a}" for a in s["attention"]] or ["- Nothing today."]) + [""]
    c = s["checks"]
    lines += ["## Checks", "", f"- Clock-guard violations: {c['clock_guard_violations']}"]
    for p in c.get("proof", []):
        lines.append(f"- No-look-ahead proof ({p['variant']}, cut {p['cut']}, {p['messages']} messages): "
                     f"{'identical' if p['identical'] else 'DIFFERENT'}")
    lines += ["", "## Variants (paper period to date)", "",
              "| Variant | Role | Return | VFV (total return) | Max DD | Closed | Win | Expectancy (90% interval) | Next-session orders |",
              "|---|---|---:|---:|---:|---:|---:|---|---|"]
    for k, v in s["variants"].items():
        e = v["expectancy_interval"]
        ei = "–" if e["mean"] is None else f"{e['mean']:+.2f}R" + (f" ({e['lo90']:+.2f}, {e['hi90']:+.2f}) {e['verdict']}" if e["lo90"] is not None else "")
        orders = "; ".join(f"{o['side']} {o['quantity']} {o['instrument_id']} @ {o['limit_price']}" for o in v["orders_next_session"]) or "none"
        lines.append(f"| {k} | {v['role']} | {_pct(v['return'])} | {_pct(v['vfv_total_return'])} | {v['max_drawdown'] * 100:.1f}% | "
                     f"{v['closed']} | {_pct(v['win_rate']) if v['win_rate'] is not None else '–'} | {ei} | {orders} |")
    ln = s["learning"]
    lines += ["", "## Learning", "", f"- Calibration ({ln['calibration_observations']} outcomes incl. the test prior): "
              + ", ".join(f"{lo:.0%}–{min(hi, 1):.0%} → {p:.0%}" for lo, hi, p in ln["calibration_table"]),
              f"- Drift (lab): CUSUM {ln['drift_lab']['statistic']} (alarm below {ln['drift_lab']['threshold']}): "
              f"{'ALARM' if ln['drift_lab']['alarm'] else 'no alarm'}",
              f"- Meta-labeling: {ln['meta_labeling'].get('status')} {ln['meta_labeling'].get('verdict', '')} "
              f"(n={ln['meta_labeling'].get('n')})", "", "| Challenger vs lab | Days | Trades | Decision | Why |",
              "|---|---:|---:|---|---|"]
    for row in ln["challengers_vs_lab"]:
        lines.append(f"| {row['variant']} | {row.get('days', '–')} | {row.get('trades', '–')} | {row['decision']} | "
                     f"{'; '.join(row.get('reasons', []))} |")
    m = s["mirror"]
    lines += ["", "## Webull sandbox mirror", "", f"- Status: {m['status']}"]
    if m.get("note"):
        lines.append(f"- {m['note']}")
    for o in m.get("placed", []):
        lines.append(f"- {o['result']}: {o['side']} {o['quantity']} {o['symbol']} limit {o['limit_usd']} USD ({o['reason']})")
    if m.get("execution_gap"):
        lines.append(f"- Execution vs model: {m['execution_gap']}")
    a = s.get("alpaca", {})
    lines += ["", "## Alpaca paper mirror (autonomous, US symbols)", "", f"- Status: {a.get('status', 'OFF')}"]
    if a.get("paper_equity_usd"):
        lines.append(f"- Book mirrored: `{a['variant']}` · Alpaca paper equity {a['paper_equity_usd']} USD")
    for o in a.get("placed", []):
        lines.append(f"- {o['result']}: {o['side']} {o['quantity']} {o['symbol']} limit {o['limit_usd']} USD ({o['reason']})")
    for sk in a.get("skipped", []):
        lines.append(f"- skipped: {sk}")
    if a.get("execution_gap"):
        lines.append(f"- Fills vs model (previous session): {a['execution_gap']}")
    t = s.get("ticket")
    if t:
        lines += ["", "## Webull ticket (manual entry via the Claude connector)", "",
                  f"- {t['status']}: {len(t['orders'])} order(s), hash `{t['hash']}`; see tickets/latest.md"]
    lines += ["", "> Paper only. Nothing here is evidence of future profit; promotions need your approval.", ""]
    return "\n".join(lines)
