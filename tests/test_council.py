"""Decision council: hallucination filter, asymmetric authority, LLM robustness, reflection discipline."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal as D

from invest_agent.agents.council import (Argument, BearAgent, BullAgent, Council, EvidencePacket, LLMCouncilMember,
                                         NeutralChair)
from invest_agent.agents.reflection import ReflectionLog

STRONG = {"edge.verdict": "CANDIDATE_EDGE", "edge.p_random_control": 0.003, "edge.net_minus_buyhold": 0.10,
          "edge.confirmation_mean": 0.001, "edge.trades": 120, "edge.expected_gain_per_trade_cad": 30.0,
          "research.ret_20d": 0.04, "research.vol_20d": 0.01, "research.caution": "", "portfolio.drawdown": 0.0,
          "pm.position_fraction": 0.3, "pm.round_trip_cost_cad": 2.0, "tax.reserve_cad": 0.0}


def test_strong_case_is_approved_full_size():
    d = Council().deliberate(EvidencePacket("A", "BUY", STRONG))
    assert d.verdict == "APPROVE" and d.size_fraction == 1.0 and d.bull_score > d.bear_score


def test_weak_or_risky_case_is_rejected_or_shrunk():
    risky = STRONG | {"research.vol_20d": 0.03, "portfolio.drawdown": 0.15, "edge.trades": 40}
    d = Council().deliberate(EvidencePacket("A", "BUY", risky))
    assert d.verdict == "REJECT"
    medium = STRONG | {"edge.trades": 40}
    m = Council().deliberate(EvidencePacket("A", "BUY", medium))
    assert m.verdict == "RESIZE" and 0.5 <= m.size_fraction < 1.0


def test_caution_flag_vetoes_buy():
    d = Council().deliberate(EvidencePacket("A", "BUY", STRONG | {"research.caution": "EVENT_BLACKOUT:EARNINGS"}))
    assert d.verdict in ("REJECT", "RESIZE") and d.size_fraction < 1.0


def test_exits_always_pass_and_council_never_adds_buys():
    c = Council()
    assert c.deliberate(EvidencePacket("A", "SELL", STRONG)).verdict == "PASS_THROUGH"
    hold = c.deliberate(EvidencePacket("A", "HOLD", STRONG))
    assert hold.verdict == "NO_VIEW"  # a great bull case on a holding never becomes a buy
    bad = STRONG | {"research.caution": "ABNORMAL_MOVE", "portfolio.drawdown": 0.2, "research.vol_20d": 0.05,
                    "edge.p_random_control": 0.5, "edge.verdict": "NO_EDGE"}
    assert c.deliberate(EvidencePacket("A", "HOLD", bad)).verdict == "SUGGEST_DERISK"


class Liar:
    name = "liar"

    def argue(self, p):
        return [Argument("liar", "FOR", "profits are guaranteed", {"edge.p_random_control": 0.0000001}, 5.0),
                Argument("liar", "FOR", "insider tip", {"news.secret_tip": True}, 5.0)]


def test_hallucination_filter_discards_misquotes_and_invented_evidence():
    weak = STRONG | {"edge.verdict": "NO_EDGE", "edge.p_random_control": 0.4, "edge.trades": 40}
    d = Council([BullAgent(), BearAgent(), Liar()]).deliberate(EvidencePacket("A", "BUY", weak))
    assert len(d.discarded) == 2 and d.verdict == "REJECT"


class FakeLLM:
    def __init__(self, out):
        self.out = out

    def estimate_cost_cad(self, prompt):
        return D("0")

    def complete(self, prompt):
        return self.out


def test_llm_member_bad_output_yields_no_arguments():
    for out in ("not json", json.dumps({"arguments": [], "order": {"side": "BUY"}}),
                json.dumps({"arguments": [{"stance": "FOR", "claim": "x", "evidence": {}, "weight": 9}]})):
        m = LLMCouncilMember("llm-bull", FakeLLM(out), "optimistic")
        assert m.argue(EvidencePacket("A", "BUY", STRONG)) == [] and m.failures == 1
    ok = json.dumps({"arguments": [{"stance": "AGAINST", "claim": "volatile", "evidence": {"research.vol_20d": 0.01},
                                    "weight": 0.5}]})
    args = LLMCouncilMember("llm-bear", FakeLLM(ok), "pessimistic").argue(EvidencePacket("A", "BUY", STRONG))
    assert NeutralChair().validate(args, EvidencePacket("A", "BUY", STRONG))[0] == args


def test_reflection_refuses_to_learn_from_small_samples():
    r = ReflectionLog(min_trades=20)
    for i in range(5):
        r.on_open("A", date(2026, 1, 1 + i), ["bull:FOR:x"])
        r.on_close("A", date(2026, 2, 1 + i), D("1"))
    assert "too few" in r.suggestions()[0]
    for i in range(40):
        r.on_open("B", date(2026, 3, 1), ["bear:AGAINST:vol" if i % 2 else "bull:FOR:mom"])
        r.on_close("B", date(2026, 3, 2), D("1") if i % 2 == 0 else D("-1"))
    s = " ".join(r.suggestions())
    assert "test in shadow" in s  # suggestions only, never applied
