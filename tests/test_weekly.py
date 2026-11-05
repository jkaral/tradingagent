"""The weekly report is deterministic and says when a Claude review is worth running."""

import json

from invest_agent.paper import weekly


def _journal(day, *, alarm=False, ok=True, closed=0, promote=False, verdict="TOO_FEW_TRADES"):
    return {"decision_day": day, "snapshot": "s", "attention": ["DRIFT ALARM: x"] if alarm else [],
            "checks": {"ok": ok},
            "variants": {"lab": {"role": "lab", "return": 0.01, "vfv_total_return": 0.02, "closed": closed,
                                 "win_rate": 0.5, "max_drawdown": 0.01,
                                 "expectancy_interval": {"mean": 0.1, "lo90": -0.2, "hi90": 0.4, "verdict": verdict}}},
            "learning": {"drift_lab": {"alarm": alarm, "alarm_on": day if alarm else None},
                         "challengers_vs_lab": [{"variant": "lab_x", "decision": "PROMOTION_CANDIDATE" if promote
                                                 else "INSUFFICIENT_EVIDENCE"}]}}


def _write(tmp_path, *journals):
    (tmp_path / "journal").mkdir()
    for j in journals:
        (tmp_path / "journal" / f"{j['decision_day']}.json").write_text(json.dumps(j))
    return tmp_path


def test_no_journals():
    from pathlib import Path
    text, flags = weekly.build(Path("does-not-exist"))
    assert "No paper journals" in text and flags == []


def test_quiet_week_needs_no_review(tmp_path):
    root = _write(tmp_path, _journal("2026-11-05"), _journal("2026-11-06", closed=2))
    text, flags = weekly.build(root, since="2026-11-05")
    assert flags == [] and "No Claude review needed" in text
    assert "| lab | lab | +1.00% | +2.00%" in text and "1 new session(s)" in text


def test_alarms_promotions_and_failed_checks_are_flagged(tmp_path):
    root = _write(tmp_path, _journal("2026-11-05"),
                  _journal("2026-11-06", ok=False, alarm=True, closed=31, promote=True, verdict="POSITIVE"))
    text, flags = weekly.build(root, since="2026-11-05")
    joined = " ".join(flags)
    for needle in ("check failed on 2026-11-06", "promotion candidate", "TOO_FEW_TRADES -> POSITIVE",
                   "drift alarm", "31 trades closed"):
        assert needle in joined
    assert "needs a Claude review" in text.splitlines()[0]
