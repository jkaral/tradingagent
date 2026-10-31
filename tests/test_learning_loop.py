"""Steps 2-3 of the learning loop: post-mortem causes, challenger validation, promotion gate."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from invest_agent.agents.challengers import ProposalRejected, compare, from_postmortems, validate_external
from invest_agent.agents.demo import CHAMPION_PARAMS
from invest_agent.agents.postmortem import ClosedTrade, TradeContext, classify
from invest_agent.agents.signals import Event, EventCalendar
from invest_agent.scorecard import SuccessCriteria

EMPTY = EventCalendar([])


def trade(*, entry=D("20"), ref=D("20"), exit_=D("19.5"), exit_ref=D("19.5"), caution=(), vol=0.01, days=10,
          edge_in=0.2, edge_out=0.2, v_in="CANDIDATE_EDGE", v_out="CANDIDATE_EDGE", gap=0.0, breaches=()):
    ctx = TradeContext("A", date(2026, 3, 2), entry, ref, D("0.001"), list(caution), vol, edge_in, v_in, list(breaches))
    return ClosedTrade(ctx, date(2026, 3, 2) + timedelta(days=days), exit_, exit_ref, (exit_ - entry) * 10,
                       edge_out, v_out, gap)


def test_winning_trades_are_not_mined():
    assert classify(trade(exit_=D("21"), exit_ref=D("21")), EMPTY) is None


@pytest.mark.parametrize("kw,cause", [
    (dict(breaches=["position above cap"]), "PROCESS"),
    (dict(caution=["STALE_DATA:120h"]), "DATA"),
    (dict(entry=D("20.40"), ref=D("20"), exit_=D("19.9"), exit_ref=D("20.1")), "EXECUTION"),
    (dict(gap=0.06), "EVENT"),
    (dict(v_out="NO_EDGE", edge_out=0.01), "REGIME"),
    (dict(), "VARIANCE"),
    (dict(exit_=D("15"), exit_ref=D("15"), vol=0.005, days=3), "UNEXPLAINED"),
])
def test_causes(kw, cause):
    assert classify(trade(**kw), EMPTY).cause == cause


def test_known_event_in_holding_window_is_event():
    cal = EventCalendar([Event(date(2026, 3, 5), "EARNINGS", "A", "t", datetime(2026, 1, 1, tzinfo=UTC))])
    pm = classify(trade(), cal)
    assert pm.cause == "EVENT" and pm.proposed_challenger["param"] == "research.earnings_window_days"


def test_only_actionable_causes_propose_challengers_and_duplicates_merge():
    pms = [classify(trade(gap=0.06), EMPTY), classify(trade(gap=0.07), EMPTY), classify(trade(), EMPTY),
           classify(trade(breaches=["x"]), EMPTY)]
    specs = from_postmortems(pms, CHAMPION_PARAMS)
    assert [s.param for s in specs] == ["research.earnings_window_days"]


@pytest.mark.parametrize("raw", [
    {"param": "risk.daily_loss_limit", "value": 1000},           # not tunable
    {"param": "risk.max_position_fraction", "value": 0.9},       # above the cap
    {"param": "council.approve_margin", "value": "high"},        # not a number
    {"param": "council.approve_margin", "value": 1.0},           # same as champion
    {"param": "council.approve_margin", "value": 1.2, "execute": True},  # smuggled field
])
def test_external_proposals_are_validated(raw):
    with pytest.raises(ProposalRejected):
        validate_external(raw, CHAMPION_PARAMS, "external:hermes")


def _curve(daily, n=200, start=D("1000")):
    d0, v, out = date(2025, 1, 1), start, []
    for i in range(n):
        v = v * (1 + D(str(daily[i % len(daily)])))
        out.append((d0 + timedelta(days=i), v))
    return out


def test_promotion_gate():
    spec = validate_external({"param": "council.approve_margin", "value": 1.5}, CHAMPION_PARAMS, "t")
    bench = {d: D("100") for d, _ in _curve([0.0])}
    champ = _curve([0.001, -0.001])
    better = _curve([0.003, -0.0005])
    c = compare(spec, champ, better, 30, 1, bench, SuccessCriteria(min_months=1))
    assert c.decision == "PROMOTION_CANDIDATE" and "not applied automatically" in c.reasons[-1]
    assert compare(spec, champ, champ, 30, 1, bench, SuccessCriteria()).decision == "KEEP_CHAMPION"
    assert compare(spec, champ[:50], better[:50], 30, 1, bench, SuccessCriteria()).decision == "INSUFFICIENT_EVIDENCE"
    # a noisy, marginal winner: may look fine alone, fails once many challengers were tried
    import random
    rng = random.Random(4)
    base = [rng.gauss(0.0004, 0.01) for _ in range(200)]
    noisy_champ = _curve(base)
    noisy_ch = _curve([b + 0.0006 + rng.gauss(0, 0.004) for b in base])
    alone = compare(spec, noisy_champ, noisy_ch, 30, 1, bench, SuccessCriteria(min_months=1))
    many = compare(spec, noisy_champ, noisy_ch, 30, 50, bench, SuccessCriteria(min_months=1))
    assert many.p_adjusted >= min(1.0, alone.p_adjusted * 50) - 1e-9
    assert many.decision == "KEEP_CHAMPION"
