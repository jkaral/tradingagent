from __future__ import annotations

import sqlite3
from decimal import Decimal as D

import pytest

from helpers import approve_p, make_proposal
from invest_agent import audit, cli
from invest_agent.db import backup, connect, migrate, open_db
from invest_agent.schemas import Side


def test_migrations_are_idempotent(tmp_path):
    conn = open_db(tmp_path / "a.db")
    assert migrate(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 1


def test_constraints_reject_bad_rows(world):
    with pytest.raises(sqlite3.IntegrityError):
        world.conn.execute("INSERT INTO operational_lots VALUES ('x','a','i','2026-01-01','-1','0','s')")


def test_audit_rows_and_proposals_are_append_only(world):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    with pytest.raises(sqlite3.DatabaseError):
        world.conn.execute("UPDATE audit_events SET actor='x'")
    with pytest.raises(sqlite3.DatabaseError):
        world.conn.execute("DELETE FROM audit_events")
    with pytest.raises(sqlite3.DatabaseError):
        world.conn.execute("UPDATE proposals SET proposal_json='{}' WHERE proposal_id=?", (p.proposal_id,))


def test_hash_chain_detects_tampering(world, tmp_path):
    ok, _ = audit.verify_chain(world.conn)
    assert ok
    copy = tmp_path / "copy.db"
    backup(world.conn, copy)
    c = sqlite3.connect(copy)
    c.execute("DROP TRIGGER audit_no_update")  # someone with file access can do this...
    c.execute("UPDATE audit_events SET event_json = replace(event_json, 'test', 'evil') WHERE seq = 1")
    c.commit()
    ok, msg = audit.verify_chain(connect(copy))
    assert not ok and "mismatch" in msg  # ...but the chain reveals it (it is not tamper-PROOF)


def test_backup_restore_round_trip(world, tmp_path):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    world.service().submit(p.proposal_id)
    dest = tmp_path / "b.db"
    backup(world.conn, dest)
    cli.main(["--db", str(tmp_path / "unused.db"), "verify-backup", "--file", str(dest)])  # exits non-zero on failure
    restored = connect(dest)
    assert restored.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1


def test_restart_resumes_from_durable_state(world, tmp_path):
    p = make_proposal(world, "HYP-CA-BOND", Side.BUY, D("10"))
    approve_p(world, p)
    r = world.service().submit(p.proposal_id)
    path = world.conn.execute("PRAGMA database_list").fetchone()[2]
    world.conn.close()
    world.conn = open_db(path)  # "restart"
    again = world.service("w-after-restart").submit(p.proposal_id)
    assert again.order_id == r.order_id and world.broker.submit_calls == 1
