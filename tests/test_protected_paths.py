"""Guardrails the weekly reviewer (or anything else) cannot loosen by adding a paper variant.

Part 1 runs on every test run: the champion and lab books are pinned, live challengers are capped, and a
new variant may not relax risk, liquidity or expectancy limits.
Part 2 runs only in CI on pull requests from agent branches (review/* or claude/*): the PR may touch only
an allow-list of paths, may only ADD test files, and must keep learning/trials.jsonl append-only.
Changing this file is itself outside the allow-list, so only the owner can relax these rules.
"""

from __future__ import annotations

import fnmatch
import os
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from invest_agent.agents.tradeplan import PlanRules
from invest_agent.paper.variants import VARIANTS, Variant, by_name

ROOT = Path(__file__).resolve().parents[1]
MAX_LIVE_CHALLENGERS = 12

# Owner-approved variants that predate these rules (lab_no_ev deliberately turns the EV check off).
GRANDFATHERED = {"champion", "lab", "lab_council", "lab_no_ev", "lab_swing", "lab_atr_target", "lab_wide_stop",
                 "lab_calibrated", "lab_usd_cash"}
KNOWN_RULES = {"tsmom_60", "breakout_20", "reversal_1d"}
BASE = PlanRules()


# ------------------------------------------------------------------------------------------------ part 1
def test_champion_and_lab_are_pinned():
    assert by_name("champion") == Variant("champion", "champion", "the approved system: detector, council and "
                                          "trade-plan gate", open_gate=False, council=True)
    assert by_name("lab") == Variant("lab", "lab", "trade-producing paper book: detector bypassed, council off, "
                                     "plan gate on")
    assert [v.name for v in VARIANTS if v.role in ("champion", "lab")] == ["champion", "lab"]


def test_variant_names_unique_and_challengers_capped():
    names = [v.name for v in VARIANTS]
    assert len(names) == len(set(names))
    assert all(v.role in ("champion", "lab", "challenger") for v in VARIANTS)
    assert sum(v.role == "challenger" for v in VARIANTS) <= MAX_LIVE_CHALLENGERS


@pytest.mark.parametrize("v", [v for v in VARIANTS if v.name not in GRANDFATHERED], ids=lambda v: v.name)
def test_new_variants_never_loosen_guardrails(v):
    r = v.plan_rules(BASE)
    assert Decimal(str(r.max_risk_fraction)) <= BASE.max_risk_fraction, "risk per trade above 1%"
    assert r.min_reward_risk >= BASE.min_reward_risk, "reward:risk floor lowered"
    assert r.min_avg_dollar_volume >= BASE.min_avg_dollar_volume, "liquidity floor lowered"
    assert r.max_participation <= BASE.max_participation, "participation cap raised"
    assert r.min_expected_r is not None and r.min_expected_r >= 0.0, "expectancy check removed or below 0"
    assert r.min_stop_atr >= BASE.min_stop_atr, "stops tighter than the base minimum"
    assert r.single_stocks == BASE.single_stocks and r.calibration == BASE.calibration
    assert v.role == "challenger"
    assert v.rules is None or set(v.rules) <= KNOWN_RULES
    assert v.fx_fee_bps is None, "cost assumptions are the owner's to change"


# ------------------------------------------------------------------------------------------------ part 2
AGENT_PREFIXES = ("review/", "claude/")
ALLOWED = ("src/invest_agent/paper/variants.py", "learning/*", "docs/reviews/*")
ADD_ONLY = ("tests/test_variant_*.py",)
HEAD_REF = os.environ.get("GITHUB_HEAD_REF", "")
agent_pr = pytest.mark.skipif(not HEAD_REF.startswith(AGENT_PREFIXES), reason="only for agent pull requests")


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def _base() -> str:
    return f"origin/{os.environ.get('GITHUB_BASE_REF') or 'main'}"


@agent_pr
def test_agent_pr_touches_only_allowed_paths():
    bad = []
    for line in _git("diff", "--name-status", f"{_base()}...HEAD").splitlines():
        status, *paths = line.split("\t")
        for p in paths:
            if any(fnmatch.fnmatch(p, g) for g in ALLOWED):
                continue
            if status.startswith("A") and any(fnmatch.fnmatch(p, g) for g in ADD_ONLY):
                continue
            bad.append(f"{status} {p}")
    assert not bad, f"agent PRs may not change these paths (owner only): {bad}"


@agent_pr
def test_agent_pr_keeps_trials_registry_append_only():
    old = _git("show", f"{_base()}:learning/trials.jsonl").replace("\r\n", "\n")
    new = (ROOT / "learning" / "trials.jsonl").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert new.startswith(old), "learning/trials.jsonl lines may be appended, never edited or removed"
