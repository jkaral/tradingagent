"""End-to-end CLI smoke test of the offline vertical slice: import -> reconcile -> evaluate -> propose -> report."""

from __future__ import annotations

import sqlite3

from conftest import CONFIG
from invest_agent import cli


def test_offline_vertical_slice(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db = str(tmp_path / "s.db")
    now = ["--db", db, "--now", "2026-10-23T14:00:00+00:00"]
    root = CONFIG.parent
    cli.main(now + ["init"])
    cli.main(now + ["register", "--config", str(CONFIG)])
    cli.main(now + ["generate-sample-data", "--out-dir", "data", "--start", "2026-08-01", "--end", "2026-10-22"])
    cli.main(now + ["load-prices", "--prices", "data/prices.synthetic.csv", "--fx", "data/fx.synthetic.csv"])
    cli.main(now + ["import-holdings", "--config", str(CONFIG), "--file", str(root / "holdings.sample.csv"),
                    "--as-of", "2026-10-23T09:00:00-04:00"])
    cli.main(now + ["review", "--config", str(CONFIG), "--report-dir", "reports"])
    out = capsys.readouterr().out
    assert "HYPOTHETICAL PAPER PORTFOLIO" in out and "Proposed orders for MANUAL entry" in out
    assert "live activation: BLOCKED" in out
    c = sqlite3.connect(db)
    pid, h = c.execute("SELECT proposal_id, content_hash FROM proposals ORDER BY rowid LIMIT 1").fetchone()
    cli.main(now + ["approve", "--config", str(CONFIG), "--proposal", pid, "--hash", h, "--approver", "me"])
    cli.main(now + ["paper-submit", "--config", str(CONFIG), "--proposal", pid, "--paper-state", "paper.json"])
    out = capsys.readouterr().out
    assert '"state": "ACKNOWLEDGED"' in out
    cli.main(["--db", db, "kill-switch", "on"])
    out = capsys.readouterr().out
    assert "BLOCKED" in out and "may still be live" in out
    assert (tmp_path / "reports").exists()
