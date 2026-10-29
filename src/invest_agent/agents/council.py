"""Decision council: bull (optimist), bear (pessimist) and a neutral chair.

Where it sits: after the portfolio manager drafts orders and before the final
risk check.

    research + strategy builder + portfolio manager + tax manager
                     │  (EvidencePacket per instrument)
                     ▼
        Bull ──arguments──►  Chair  ◄──arguments── Bear
                     │  CouncilDecision (approve / resize down / reject / suggest de-risk)
                     ▼
              Risk & compliance (final, cannot be overridden) ──► execution

Authority (asymmetric on purpose):
* The council may APPROVE a draft buy, SHRINK it, or REJECT it, and may
  SUGGEST selling an existing holding to reduce risk.
* It can never create a buy the strategy builder did not propose, enlarge an
  order, or override risk & compliance. Exits proposed by tested rules pass
  through (reducing risk is never blocked).

Hallucination filter: every argument must cite evidence ids that exist in the
packet, and the value it quotes must match the packet's value. Arguments that
fail are discarded and counted. LLM members (optional; budget is $0 today) go
through the same filter and a strict JSON schema.

Default members are deterministic rule sets, so the council is reproducible
and testable. Weights are fixed parameters; the reflection loop may *suggest*
changes but never applies them.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..research import FORBIDDEN_KEYS, ModelClient


@dataclass(frozen=True)
class EvidencePacket:
    """Facts about one instrument for one decision, each addressable by id."""

    instrument_id: str
    action: Literal["BUY", "SELL", "HOLD"]  # what the portfolio manager drafted
    facts: dict[str, float | str | bool]

    def get(self, key: str):
        return self.facts.get(key)


@dataclass(frozen=True)
class Argument:
    member: str
    stance: Literal["FOR", "AGAINST"]
    claim: str
    evidence: dict[str, float | str | bool]  # evidence id -> value quoted
    weight: float


@dataclass
class CouncilDecision:
    instrument_id: str
    drafted: str
    verdict: Literal["APPROVE", "RESIZE", "REJECT", "PASS_THROUGH", "SUGGEST_DERISK", "NO_VIEW"]
    size_fraction: float  # 0..1 multiplier on the drafted quantity
    bull_score: float
    bear_score: float
    arguments: list[Argument]
    discarded: list[str] = field(default_factory=list)
    rationale: str = ""


class CouncilMember(Protocol):
    name: str

    def argue(self, p: EvidencePacket) -> list[Argument]: ...


def _f(p: EvidencePacket, k: str, default: float = 0.0) -> float:
    v = p.get(k)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


class BullAgent:
    """Optimist: builds the case FOR acting on the drafted buy."""

    name = "bull"

    def argue(self, p: EvidencePacket) -> list[Argument]:
        a = []
        if p.get("edge.verdict") == "CANDIDATE_EDGE":
            a.append(Argument(self.name, "FOR", "the rule passed the profit detector",
                              {"edge.verdict": "CANDIDATE_EDGE"}, 1.0))
        if _f(p, "edge.p_random_control", 1) < 0.01:
            a.append(Argument(self.name, "FOR", "beats random timing in more than 99% of trials",
                              {"edge.p_random_control": p.get("edge.p_random_control")}, 0.75))
        if _f(p, "edge.net_minus_buyhold") > 0.05:
            a.append(Argument(self.name, "FOR", "after-cost return exceeds buy-and-hold by more than 5 pts a year",
                              {"edge.net_minus_buyhold": p.get("edge.net_minus_buyhold")}, 0.5))
        if _f(p, "edge.confirmation_mean") > 0:
            a.append(Argument(self.name, "FOR", "still profitable in the most recent 30% of history",
                              {"edge.confirmation_mean": p.get("edge.confirmation_mean")}, 0.5))
        if _f(p, "research.ret_20d") > 0:
            a.append(Argument(self.name, "FOR", "price momentum over 20 days is positive",
                              {"research.ret_20d": p.get("research.ret_20d")}, 0.25))
        return a


class BearAgent:
    """Pessimist: builds the case AGAINST, and for reducing existing risk."""

    name = "bear"

    def argue(self, p: EvidencePacket) -> list[Argument]:
        a = []
        if _f(p, "edge.trades") < 60:
            a.append(Argument(self.name, "AGAINST", "fewer than 60 trades of evidence: the edge may be luck",
                              {"edge.trades": p.get("edge.trades")}, 0.75))
        if _f(p, "edge.p_random_control", 1) > 0.02:
            a.append(Argument(self.name, "AGAINST", "random timing comes close to this rule",
                              {"edge.p_random_control": p.get("edge.p_random_control")}, 0.5))
        if _f(p, "research.vol_20d") > 0.02:
            a.append(Argument(self.name, "AGAINST", "daily volatility above 2%: wide swings for a small account",
                              {"research.vol_20d": p.get("research.vol_20d")}, 0.75))
        if _f(p, "portfolio.drawdown") > 0.10:
            a.append(Argument(self.name, "AGAINST", "account is more than 10% below its peak",
                              {"portfolio.drawdown": p.get("portfolio.drawdown")}, 1.0))
        if _f(p, "pm.position_fraction") > 0.40:
            a.append(Argument(self.name, "AGAINST", "this order would put more than 40% of equity in one stock",
                              {"pm.position_fraction": p.get("pm.position_fraction")}, 0.5))
        if _f(p, "edge.expected_gain_per_trade_cad") < 3 * _f(p, "pm.round_trip_cost_cad"):
            a.append(Argument(self.name, "AGAINST", "expected gain per trade is under 3x its round-trip cost",
                              {"edge.expected_gain_per_trade_cad": p.get("edge.expected_gain_per_trade_cad"),
                               "pm.round_trip_cost_cad": p.get("pm.round_trip_cost_cad")}, 0.75))
        if p.get("research.caution"):
            a.append(Argument(self.name, "AGAINST", "data research raised a caution flag",
                              {"research.caution": p.get("research.caution")}, 1.5))
        return a


# ---------------------------------------------------------------------------
# Optional LLM member (same contract, strict schema, same hallucination filter)
# ---------------------------------------------------------------------------


class _LLMArg(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stance: Literal["FOR", "AGAINST"]
    claim: str = Field(max_length=300)
    evidence: dict[str, float | str | bool] = Field(min_length=1, max_length=5)
    weight: float = Field(ge=0, le=1)


class _LLMArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arguments: list[_LLMArg] = Field(max_length=8)


class LLMCouncilMember:
    """Wraps a model as a council member. Output that is not valid JSON in the
    schema yields no arguments (the council then decides without it)."""

    def __init__(self, name: str, client: ModelClient, persona: str):
        self.name, self.client, self.persona = name, client, persona
        self.failures = 0

    def argue(self, p: EvidencePacket) -> list[Argument]:
        prompt = (f"You are the {self.persona} member of an investment council. Use ONLY these facts, cite their ids "
                  f"and exact values. Facts: {json.dumps(p.facts, sort_keys=True)}. Reply as JSON "
                  '{"arguments":[{"stance":"FOR|AGAINST","claim":"...","evidence":{"id":value},"weight":0..1}]}')
        try:
            raw = json.loads(self.client.complete(prompt))
            if any(FORBIDDEN_KEYS.search(k) for k in raw if isinstance(raw, dict)):
                raise ValueError("forbidden keys")
            parsed = _LLMArgs.model_validate(raw)
        except (ValueError, ValidationError, TypeError, json.JSONDecodeError):
            self.failures += 1
            return []
        return [Argument(self.name, x.stance, x.claim, x.evidence, x.weight) for x in parsed.arguments]


# ---------------------------------------------------------------------------
# Chair
# ---------------------------------------------------------------------------


def _matches(quoted, actual) -> bool:
    if isinstance(actual, bool) or isinstance(quoted, bool):
        return quoted == actual
    if isinstance(actual, (int, float)) and isinstance(quoted, (int, float)):
        return math.isclose(float(quoted), float(actual), rel_tol=1e-6, abs_tol=1e-9)
    return quoted == actual


class NeutralChair:
    """Validates every argument, weighs both sides and decides. Ties and thin cases go
    to the status quo (do nothing), because acting needs a reason and waiting does not."""

    name = "chair"

    def __init__(self, approve_margin: float = 1.0, full_size_margin: float = 2.5, derisk_margin: float = 2.0):
        self.approve_margin, self.full_size_margin, self.derisk_margin = approve_margin, full_size_margin, derisk_margin

    def validate(self, args: list[Argument], p: EvidencePacket) -> tuple[list[Argument], list[str]]:
        ok, bad = [], []
        for a in args:
            missing = [k for k in a.evidence if k not in p.facts]
            wrong = [k for k, v in a.evidence.items() if k in p.facts and not _matches(v, p.facts[k])]
            if missing or wrong or not a.evidence:
                bad.append(f"{a.member}: '{a.claim}' cites unknown {missing} or misquoted {wrong}")
            else:
                ok.append(a)
        return ok, bad

    def decide(self, p: EvidencePacket, args: list[Argument]) -> CouncilDecision:
        valid, discarded = self.validate(args, p)
        bull = sum(a.weight for a in valid if a.stance == "FOR")
        bear = sum(a.weight for a in valid if a.stance == "AGAINST")
        net = bull - bear
        if p.action == "SELL":
            return CouncilDecision(p.instrument_id, "SELL", "PASS_THROUGH", 1.0, bull, bear, valid, discarded,
                                   "exits proposed by tested rules always pass (risk reduction)")
        if p.action == "HOLD":
            if bear - bull >= self.derisk_margin:
                return CouncilDecision(p.instrument_id, "HOLD", "SUGGEST_DERISK", 1.0, bull, bear, valid, discarded,
                                       f"bear case outweighs bull by {bear - bull:.2f}: suggest selling the holding")
            return CouncilDecision(p.instrument_id, "HOLD", "NO_VIEW", 0.0, bull, bear, valid, discarded, "keep holding")
        if net < self.approve_margin:
            return CouncilDecision(p.instrument_id, "BUY", "REJECT", 0.0, bull, bear, valid, discarded,
                                   f"net case {net:.2f} below approval margin {self.approve_margin}")
        frac = min(1.0, 0.5 + 0.5 * (net - self.approve_margin) / (self.full_size_margin - self.approve_margin))
        verdict = "APPROVE" if frac >= 1.0 else "RESIZE"
        return CouncilDecision(p.instrument_id, "BUY", verdict, frac, bull, bear, valid, discarded,
                               f"net case {net:.2f}; size {frac:.0%} of the drafted order")


class Council:
    def __init__(self, members: list[CouncilMember] | None = None, chair: NeutralChair | None = None):
        self.members = members or [BullAgent(), BearAgent()]
        self.chair = chair or NeutralChair()

    def deliberate(self, p: EvidencePacket) -> CouncilDecision:
        args: list[Argument] = []
        for m in self.members:
            args += m.argue(p)
        return self.chair.decide(p, args)
