from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

from invest_agent.db import open_db
from invest_agent.milestones import check, load_plan

PROFILE = Path(__file__).resolve().parents[1] / "config" / "owner-profile.toml"
T0 = datetime(2026, 11, 1, tzinfo=UTC)


def test_plan_loads_in_order():
    plan = load_plan(PROFILE)
    assert [str(m.threshold) for m in plan.milestones] == ["5000", "15000", "30000"]
    assert plan.milestones[0].model == "claude-haiku-5-5"


def test_fires_once_with_hysteresis(tmp_path):
    conn, plan = open_db(tmp_path / "m.db"), load_plan(PROFILE)
    assert check(conn, "a", plan, equity=D("4999"), net_deposits=D("3000"), now=T0) == []
    a = check(conn, "a", plan, equity=D("5050"), net_deposits=D("3000"), now=T0 + timedelta(days=1))
    assert len(a) == 1 and a[0].kind == "REACHED" and "Claude Haiku 5.5" in a[0].message
    assert "2050.00 from trading" in a[0].message
    # hovering around the line: no repeat
    assert check(conn, "a", plan, equity=D("4900"), net_deposits=D("3000"), now=T0 + timedelta(days=2)) == []
    assert check(conn, "a", plan, equity=D("5100"), net_deposits=D("3000"), now=T0 + timedelta(days=3)) == []
    # big drop below 80%: step-back notice, then re-armed
    b = check(conn, "a", plan, equity=D("3900"), net_deposits=D("3000"), now=T0 + timedelta(days=4))
    assert b[0].kind == "FELL_BELOW"
    assert check(conn, "a", plan, equity=D("5000"), net_deposits=D("3000"), now=T0 + timedelta(days=5))[0].kind == "REACHED"
    n = conn.execute("SELECT COUNT(*) FROM audit_events WHERE event_type LIKE 'MILESTONE_%'").fetchone()[0]
    assert n == 3


def test_deposits_only_growth_is_called_out(tmp_path):
    conn, plan = open_db(tmp_path / "m.db"), load_plan(PROFILE)
    a = check(conn, "a", plan, equity=D("5000"), net_deposits=D("5200"), now=T0)
    assert "reached through deposits" in a[0].message


def test_jump_past_several_milestones(tmp_path):
    conn, plan = open_db(tmp_path / "m.db"), load_plan(PROFILE)
    a = check(conn, "a", plan, equity=D("16000"), net_deposits=D("10000"), now=T0)
    assert [x.model for x in a] == ["claude-haiku-5-5", "claude-sonnet-5-5"]
