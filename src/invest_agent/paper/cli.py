"""invest-agent-paper: run and operate the paper-trading pipeline.

    invest-agent-paper run                    daily cycle (after 18:30 Toronto time on weekdays)
    invest-agent-paper run --offline          reuse the latest data snapshot (no download)
    invest-agent-paper report                 print the latest report
    invest-agent-paper weekly [--since DAY]   weekly report from the journals (no AI; says if a review is needed)
    invest-agent-paper secrets set NAME       store a secret in the OS keychain (hidden prompt)
    invest-agent-paper secrets status         which secrets are set (never shows values)
    invest-agent-paper webull check           read-only: accounts, balance, positions; saves raw responses
    invest-agent-paper alpaca check           read-only: Alpaca paper account status and positions
    invest-agent-paper kill on|off            stop / allow sandbox orders (decisions and learning continue)
    invest-agent-paper schedule               print the Windows Task Scheduler command (does not run it)
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from . import pipeline


def _cfg(args):
    return pipeline.load_config(args.config)


def cmd_run(args) -> int:
    s = pipeline.run_day(_cfg(args), offline=args.offline)
    print(f"{s.get('status')}: decision day {s['decision_day']}; report: {Path(_cfg(args).root) / 'reports' / 'latest.md'}")
    for a in s.get("attention", []):
        print(f"  ! {a}")
    return 0 if s.get("status") in ("OK",) or str(s.get("status", "")).startswith("WAITING") else 2


def cmd_report(args) -> int:
    p = Path(_cfg(args).root) / "reports" / "latest.md"
    print(p.read_text(encoding="utf-8") if p.exists() else "No report yet: run `invest-agent-paper run`.")
    return 0


def cmd_weekly(args) -> int:
    from . import weekly

    root = Path(args.root or _cfg(args).root)
    text, flags = weekly.build(root, since=args.since, review_day=args.day)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
        print(text)
    print(f"needs_claude_review={'true' if flags else 'false'}", file=sys.stderr)
    return 0


def cmd_secrets(args) -> int:
    from .. import secretstore

    if args.action == "status":
        for k, v in secretstore.describe().items():
            print(f"{k}: {'set' if v else 'NOT SET'}")
        return 0
    if not args.name:
        print("usage: invest-agent-paper secrets set NAME", file=sys.stderr)
        return 2
    value = getpass.getpass(f"Paste {args.name} (input hidden, Enter to save): ")
    secretstore.set_secret(args.name, value.strip())
    print(f"saved {args.name} in the OS keychain")
    return 0


def cmd_webull(args) -> int:
    from ..broker.webull import FieldMap, MappingUnconfirmed, WebullError, extract_accounts, extract_positions

    cfg = _cfg(args)
    client = pipeline._default_client(cfg, Path(cfg.root))
    raw_dir = Path(cfg.root) / "webull-raw"
    try:
        accts = client.accounts()
    except WebullError as e:
        print(f"account list failed: {e}\n(INVALID_TOKEN usually means a signature or key problem; 403 = wrong keys or "
              f"the sandbox Trading API is not approved yet). Raw responses: {raw_dir}")
        return 2
    try:
        rows = extract_accounts(accts, FieldMap())
        print("Sandbox accounts:")
        for r in rows:
            print(f"  account_id={r['account_id']}  type={r['account_type']}")
    except MappingUnconfirmed as e:
        print(f"accounts response not recognised: {e}\nOpen the newest file in {raw_dir} and tell Claude its shape.")
        return 2
    acct = cfg.webull_account_id or (rows[0]["account_id"] if len(rows) == 1 else "")
    if not acct:
        print("Several accounts: put the paper one in config/paper.toml under [webull] account_id, then re-run.")
        return 0
    for what, fn in (("balance", client.balance), ("positions", client.positions)):
        try:
            fn(acct)
            print(f"{what}: OK (raw saved)")
        except WebullError as e:
            print(f"{what}: FAILED {e}. If it says a parameter is missing, the account query name may differ "
                  f"(config [webull] account_param, currently {cfg.webull_account_param!r}).")
            return 2
    try:
        pos = extract_positions(client.positions(acct), FieldMap())
        print(f"positions parsed: {pos or 'none'}")
    except MappingUnconfirmed as e:
        print(f"positions not recognised with the candidate field names: {e}")
        return 2
    print("\nNext: compare the saved raw files in", raw_dir, "with the parsed values above. If they match, set\n"
          "  [webull] account_id = \"" + str(acct) + "\", fields_confirmed = true, mirror_enabled = true\n"
          "in config/paper.toml. The next `run` will place sandbox orders.")
    return 0


def cmd_alpaca(args) -> int:
    """Read-only: account status and positions. Places no orders."""
    from .. import secretstore
    from ..broker.alpaca import AlpacaError, AlpacaPaper

    cfg = _cfg(args)
    try:
        c = AlpacaPaper(secretstore.get("alpaca.paper.key_id"), secretstore.get("alpaca.paper.secret_key"),
                        raw_dir=Path(cfg.root) / "alpaca-raw")
        a = c.account()
        print(f"Alpaca PAPER account: status={a.get('status')} currency={a.get('currency')} equity={a.get('equity')} "
              f"cash={a.get('cash')} trading_blocked={a.get('trading_blocked')}")
        print(f"positions: {c.positions() or 'none'}")
    except secretstore.SecretMissing as e:
        print(f"keys missing: {e}")
        return 2
    except AlpacaError as e:
        print(f"Alpaca check failed: {e} (401/403 = wrong or live keys; paper keys come from the Paper dashboard)")
        return 2
    print("OK. The daily run will mirror the configured book's US orders into this paper account.")
    return 0


def cmd_kill(args) -> int:
    p = Path(_cfg(args).root) / "KILL"
    p.parent.mkdir(parents=True, exist_ok=True)
    if args.state == "on":
        p.write_text("sandbox orders stopped\n", encoding="utf-8")
    else:
        p.unlink(missing_ok=True)
    print(f"kill switch {args.state}")
    return 0


def cmd_schedule(args) -> int:
    repo = Path.cwd().resolve()
    exe = repo / ".venv" / "Scripts" / "invest-agent-paper.exe"
    print("Run this ONCE in a normal (not admin) Command Prompt to schedule weekdays at 18:45 local time:\n")
    print(f'schtasks /Create /TN "invest-agent paper" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 18:45 '
          f'/TR "cmd /c cd /d \\"{repo}\\" && \\"{exe}\\" run >> var\\paper\\scheduler.log 2>&1"')
    print("\nThe laptop must be on and awake at that time. Remove with: schtasks /Delete /TN \"invest-agent paper\"")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="invest-agent-paper")
    p.add_argument("--config", default="config/paper.toml")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--offline", action="store_true")
    r.set_defaults(fn=cmd_run)
    sub.add_parser("report").set_defaults(fn=cmd_report)
    wk = sub.add_parser("weekly")
    wk.add_argument("--root", help="paper state folder (default: root in the config)")
    wk.add_argument("--since", help="last reviewed decision day, YYYY-MM-DD")
    wk.add_argument("--day", help="review date for the title")
    wk.add_argument("--out", help="write the report here instead of printing it")
    wk.set_defaults(fn=cmd_weekly)
    s = sub.add_parser("secrets")
    s.add_argument("action", choices=["set", "status"])
    s.add_argument("name", nargs="?")
    s.set_defaults(fn=cmd_secrets)
    w = sub.add_parser("webull")
    w.add_argument("action", choices=["check"])
    w.set_defaults(fn=cmd_webull)
    al = sub.add_parser("alpaca")
    al.add_argument("action", choices=["check"])
    al.set_defaults(fn=cmd_alpaca)
    k = sub.add_parser("kill")
    k.add_argument("state", choices=["on", "off"])
    k.set_defaults(fn=cmd_kill)
    sub.add_parser("schedule").set_defaults(fn=cmd_schedule)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
