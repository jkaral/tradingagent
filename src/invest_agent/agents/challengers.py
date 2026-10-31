"""Step 3 of the learning loop: fixes become challengers, run in shadow, never edits.

1. Post-mortems propose parameter changes (``PostMortem.proposed_challenger``).
2. Each distinct proposal becomes a ``ChallengerSpec``, a versioned variant of the
   champion's parameters.
3. Champion and challengers run over the SAME data (shadow: nothing trades).
4. A challenger is a PROMOTION_CANDIDATE only if:
   * enough evidence: >= ``min_days`` common days and >= ``min_trades`` challenger trades;
   * it beats the champion on daily returns, one-sided, Bonferroni-adjusted for the
     number of challengers tested (so trying many variants doesn't manufacture a winner);
   * it does not "look bad" on the owner's success criteria, with VFV as benchmark.
5. Promotion is a RECOMMENDATION. It takes effect only when you approve it as a new
   parameter version; nothing here edits the live configuration.

Optional external proposers (e.g. a Hermes Agent / GEPA-style optimiser reading the
decision log) may suggest specs through ``validate_external``; they go through the
same allow-list, range checks and the same gate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..scorecard import SuccessCriteria, evaluate as score
from .edge import _t_test
from .postmortem import PostMortem

# Allowed parameters and safe ranges. A proposal outside these is rejected, whoever made it.
ALLOWED: dict[str, tuple[float, float]] = {
    "council.approve_margin": (0.5, 3.0),
    "pm.limit_tolerance_bps": (5, 100),
    "research.earnings_window_days": (0, 10),
    "research.max_stale_hours": (24, 120),
    "risk.max_position_fraction": (0.1, 0.5),  # never above the current cap
}


@dataclass(frozen=True)
class ChallengerSpec:
    id: str
    param: str
    value: float
    origin: str  # e.g. "postmortem:EVENT" or "external:hermes"
    rationale: str


@dataclass
class Comparison:
    spec: ChallengerSpec
    days: int
    challenger_trades: int
    mean_daily_edge: float  # challenger minus champion, daily return
    p_value: float
    p_adjusted: float
    champion_return: float
    challenger_return: float
    scorecard_verdict: str
    decision: str  # PROMOTION_CANDIDATE | KEEP_CHAMPION | INSUFFICIENT_EVIDENCE
    reasons: list[str] = field(default_factory=list)


class ProposalRejected(ValueError):
    pass


def validate_external(raw: dict, champion: dict, origin: str) -> ChallengerSpec:
    """Validate a proposal from an outside optimiser (LLM agent, GEPA, ...). Untrusted input."""
    if set(raw) - {"param", "value", "rationale"}:
        raise ProposalRejected(f"unexpected fields {sorted(set(raw) - {'param', 'value', 'rationale'})}")
    param, value = raw.get("param"), raw.get("value")
    if param not in ALLOWED:
        raise ProposalRejected(f"parameter {param!r} is not tunable by challengers")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProposalRejected("value must be a number")
    lo, hi = ALLOWED[param]
    if not lo <= value <= hi:
        raise ProposalRejected(f"{param}={value} outside allowed range [{lo}, {hi}]")
    if value == champion.get(param):
        raise ProposalRejected("same as champion")
    return ChallengerSpec(f"{origin}:{param}={value}", param, float(value), origin,
                          str(raw.get("rationale", ""))[:300])


def from_postmortems(pms: list[PostMortem], champion: dict) -> list[ChallengerSpec]:
    seen, out = set(), []
    for pm in pms:
        prop = pm.proposed_challenger
        if not prop:
            continue
        key = (prop["param"], prop["value"])
        if key in seen:
            continue
        seen.add(key)
        try:
            out.append(validate_external({"param": prop["param"], "value": prop["value"],
                                          "rationale": pm.lesson}, champion, f"postmortem:{pm.cause}"))
        except ProposalRejected:
            continue
    return out


def _daily_returns(curve: list[tuple[date, Decimal]]) -> dict[date, float]:
    out = {}
    for (d0, v0), (d1, v1) in zip(curve, curve[1:]):
        if v0:
            out[d1] = float(v1 / v0 - 1)
    return out


def compare(spec: ChallengerSpec, champion_curve, challenger_curve, challenger_trades: int, n_challengers: int,
            benchmark: dict, criteria: SuccessCriteria, *, min_days: int = 120, min_trades: int = 10,
            alpha: float = 0.05) -> Comparison:
    a, b = _daily_returns(champion_curve), _daily_returns(challenger_curve)
    common = sorted(set(a) & set(b))
    diff = [b[d] - a[d] for d in common]
    _, p = _t_test(diff)
    p_adj = min(1.0, p * max(n_challengers, 1))
    mean = sum(diff) / len(diff) if diff else 0.0
    ch_ret = float(challenger_curve[-1][1] / challenger_curve[0][1] - 1) if challenger_curve else 0.0
    cp_ret = float(champion_curve[-1][1] / champion_curve[0][1] - 1) if champion_curve else 0.0
    dates = [d for d, _ in challenger_curve if d in benchmark]
    vals = [v for d, v in challenger_curve if d in benchmark]
    verdict = "NOT_YET_MEASURABLE"
    if len(dates) > 2:
        verdict = score(criteria, dates, vals, [Decimal(0)] * len(vals), [benchmark[d] for d in dates]).verdict
    reasons = []
    if len(common) < min_days or challenger_trades < min_trades:
        decision = "INSUFFICIENT_EVIDENCE"
        reasons.append(f"need >= {min_days} days and >= {min_trades} trades; have {len(common)} and {challenger_trades}")
    else:
        if mean <= 0:
            reasons.append("does not beat the champion on average")
        if p_adj >= alpha:
            reasons.append(f"not significant after adjusting for {n_challengers} challengers (p_adj={p_adj:.3f})")
        if verdict == "LOOKS_BAD":
            reasons.append("fails the success criteria (VFV benchmark, monthly loss, drawdown)")
        decision = "KEEP_CHAMPION" if reasons else "PROMOTION_CANDIDATE"
        if decision == "PROMOTION_CANDIDATE":
            reasons.append("recommend: approve as a new parameter version; not applied automatically")
    return Comparison(spec, len(common), challenger_trades, mean, p, p_adj, cp_ret, ch_ret, verdict, decision, reasons)
