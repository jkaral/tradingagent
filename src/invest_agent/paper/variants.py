"""The champion and the shadow 'lab': every variant runs every day on the same data, nothing is applied.

* champion   the system as approved: profit detector on, council on, trade-plan gate on. Today it holds
             cash, because no rule has passed the detector.
* lab        detector bypassed, council off, trade-plan gate on. It exists to PRODUCE trades on paper, so
             the plan, its probabilities and execution can be measured. It is not evidence of an edge.
* lab_*      one change each, taken from the Nov 2026 test findings, compared against ``lab``.

A variant is promoted only through the challenger gate (enough days and trades, a significant win
after adjusting for every variant tried, no LOOKS_BAD scorecard) AND the owner's approval.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from decimal import Decimal

from ..agents.tradeplan import PlanRules


@dataclass(frozen=True)
class Variant:
    name: str
    role: str  # champion | lab | challenger
    rationale: str
    open_gate: bool = True
    council: bool = False
    plan_overrides: tuple[tuple[str, object], ...] = ()
    rules: tuple[str, ...] | None = None
    calibrated: bool = False
    fx_fee_bps: Decimal | None = None  # None = cost model assumption
    tags: tuple[str, ...] = field(default=())

    def plan_rules(self, base: PlanRules) -> PlanRules:
        return replace(base, **dict(self.plan_overrides)) if self.plan_overrides else base


VARIANTS: tuple[Variant, ...] = (
    Variant("champion", "champion", "the approved system: detector, council and trade-plan gate", open_gate=False, council=True),
    Variant("lab", "lab", "trade-producing paper book: detector bypassed, council off, plan gate on"),
    Variant("lab_council", "challenger", "does the council add value once trades exist? (it rejected all 50 plans in testing)",
            council=True),
    Variant("lab_no_ev", "challenger", "control: without the positive-expectancy rule",
            plan_overrides=(("min_expected_r", None),)),
    Variant("lab_swing", "challenger", "align signal and plan horizons: drop the 1-day reversal rule",
            rules=("tsmom_60", "breakout_20")),
    Variant("lab_atr_target", "challenger", "unbiased target: entry + 3 ATR with a 1.5 ATR minimum stop (the 60-day-high "
            "target only qualified after pullbacks)", plan_overrides=(("target_mode", "ATR"), ("min_stop_atr", 1.5))),
    Variant("lab_wide_stop", "challenger", "stops at least 2 ATR away (17 of 30 test stops hit on the entry day)",
            plan_overrides=(("min_stop_atr", 2.0),)),
    Variant("lab_calibrated", "challenger", "use learned, point-in-time calibration of the chance of hitting target",
            calibrated=True),
    Variant("lab_usd_cash", "challenger", "as lab, but US trades from a USD balance (no conversion fee)",
            fx_fee_bps=Decimal("0")),
)


def by_name(name: str) -> Variant:
    for v in VARIANTS:
        if v.name == name:
            return v
    raise KeyError(f"unknown variant {name!r}; known: {[v.name for v in VARIANTS]}")
