"""Profit ("edge") detection: is a strategy's after-cost return distinguishable from luck?

Input is a strategy's daily NET return series (already lagged one bar and
charged trading costs) plus the instrument's own daily returns and the
strategy's daily exposure. The detector asks four questions, all of which must
pass before a strategy is even allowed to paper-trade:

1. Enough evidence?  at least ``min_trades`` position changes and ``min_days``.
2. Better than zero after costs?  one-sided t-test on mean daily net return,
   Bonferroni-adjusted for every strategy tried (multiple-testing control).
3. Better than random timing?  the same number of exposure days placed at
   random (seeded) must rarely do as well ("random control").
4. Does it hold up later?  the mean must be positive in BOTH the first 70%
   (discovery) and last 30% (confirmation) of the history.

The verdict is NO_EDGE, INSUFFICIENT_EVIDENCE or CANDIDATE_EDGE. A
CANDIDATE_EDGE is permission to paper-trade under observation, not evidence
of future profit. Statistics use floats; nothing here touches money.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from enum import StrEnum


class Verdict(StrEnum):
    NO_EDGE = "NO_EDGE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    CANDIDATE_EDGE = "CANDIDATE_EDGE"


@dataclass(frozen=True)
class EdgeConfig:
    min_trades: int = 30
    min_days: int = 250
    alpha: float = 0.05
    random_controls: int = 300
    confirmation_fraction: float = 0.30
    seed: int = 12345


@dataclass
class EdgeReport:
    strategy: str
    verdict: Verdict
    days: int
    trades: int
    mean_daily_net: float
    annualised_net: float
    t_stat: float
    p_value: float
    p_adjusted: float
    p_random_control: float
    discovery_mean: float
    confirmation_mean: float
    buy_and_hold_annualised: float
    reasons: list[str] = field(default_factory=list)


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _t_test(xs: list[float]) -> tuple[float, float]:
    """One-sided t statistic and p-value for mean > 0 (normal approximation, n large)."""
    n = len(xs)
    if n < 2:
        return 0.0, 1.0
    m = _mean(xs)
    var = sum((x - m) ** 2 for x in xs) / (n - 1)
    if var == 0:
        return (math.inf, 0.0) if m > 0 else (0.0, 1.0)
    t = m / math.sqrt(var / n)
    p = 0.5 * math.erfc(t / math.sqrt(2))
    return t, p


def evaluate(name: str, net: list[float], asset_returns: list[float], exposure: list[float], trades: int,
             n_trials: int, cfg: EdgeConfig = EdgeConfig()) -> EdgeReport:
    if not (len(net) == len(asset_returns) == len(exposure)):
        raise ValueError("series must align")
    days = len(net)
    reasons: list[str] = []
    t, p = _t_test(net)
    p_adj = min(1.0, p * max(n_trials, 1))
    m = _mean(net)
    cut = int(days * (1 - cfg.confirmation_fraction))
    disc, conf = _mean(net[:cut]), _mean(net[cut:])
    # Random-timing control: same number of exposed days, random placement, no costs
    # (generous to the control, so beating it is a stricter test).
    rng = random.Random(cfg.seed)
    exposed = sum(1 for e in exposure if e > 0)
    beats = 0
    if exposed:
        idx = list(range(days))
        for _ in range(cfg.random_controls):
            pick = rng.sample(idx, exposed)
            if sum(asset_returns[i] for i in pick) / days >= m:
                beats += 1
    p_rand = (beats + 1) / (cfg.random_controls + 1)
    bh = _mean(asset_returns) * 252
    if days < cfg.min_days or trades < cfg.min_trades:
        verdict = Verdict.INSUFFICIENT_EVIDENCE
        reasons.append(f"need >= {cfg.min_days} days and >= {cfg.min_trades} trades; have {days} and {trades}")
    else:
        if m <= 0:
            reasons.append("mean daily return after costs is not positive")
        if p_adj >= cfg.alpha:
            reasons.append(f"not significant after adjusting for {n_trials} strategies tried (p_adj={p_adj:.3f})")
        if p_rand >= cfg.alpha:
            reasons.append(f"random timing did as well {p_rand:.0%} of the time")
        if disc <= 0 or conf <= 0:
            reasons.append("not positive in both discovery and confirmation periods")
        verdict = Verdict.NO_EDGE if reasons else Verdict.CANDIDATE_EDGE
        if verdict is Verdict.CANDIDATE_EDGE:
            reasons.append("passes all tests: paper-trade only, keep monitoring; not evidence of future profit")
    return EdgeReport(name, verdict, days, trades, m, m * 252, t, p, p_adj, p_rand, disc, conf, bh, reasons)
