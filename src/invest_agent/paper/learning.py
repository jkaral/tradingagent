"""How the system learns from paper trading, without fitting itself to noise.

1. Calibration (``Calibrator``): the plan says "p% chance of reaching the target". Each completed plan is
   a yes/no outcome. A Beta-binomial per probability bucket shrinks the stated p toward what actually
   happened; the prior starts at the stated p with modest weight, plus the real-data test outcomes
   (config/learning-prior.json). Tables are dated and used ONLY for decisions after that date.
2. Drift (``cusum``): a one-sided CUSUM of (realized R - expected R). It alarms when plans keep
   underperforming their own estimates, and that is when to stop and review.
3. Expectancy with uncertainty (``bootstrap_expectancy``): mean R per trade with a 90% interval. A
   variant is not "profitable" until the whole interval is above zero.
4. Champion / challenger (``compare_variants``): reuses agents.challengers.compare (enough days and
   trades, Bonferroni-adjusted significance across every variant, VFV scorecard).
5. Meta-labeling (``MetaLabeler``): a small logistic model that learns which plans tend to fail. It
   trains only with >= 200 completed plans and is judged on purged walk-forward folds against a coin
   flip. It is advisory: it never sizes, blocks or approves anything on its own.
6. Execution gap (``execution_gap``): Webull sandbox fills vs the model's assumed fills.
What never happens automatically: changing limits, rules, sizes or the champion.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass
from datetime import date
from pathlib import Path

BUCKETS = (0.0, 0.2, 0.3, 0.4, 0.5, 1.01)


# ---------------------------------------------------------------------------- 1. calibration
@dataclass
class Calibrator:
    prior_weight: float = 10.0  # pseudo-observations at the stated probability

    def fit(self, observations: list[tuple[float, bool]]) -> tuple[tuple[float, float, float], ...]:
        rows = []
        for lo, hi in zip(BUCKETS, BUCKETS[1:]):
            xs = [(p, h) for p, h in observations if lo <= p < hi]
            mid = sum(p for p, _ in xs) / len(xs) if xs else (lo + min(hi, 1.0)) / 2
            a = self.prior_weight * mid + sum(1 for _, h in xs if h)
            b = self.prior_weight * (1 - mid) + sum(1 for _, h in xs if not h)
            rows.append((lo, hi, round(a / (a + b), 6)))
        return tuple(rows)


def load_prior(path: Path) -> list[tuple[float, bool]]:
    """Expand the bucket summary of the real-data tests into (p, hit) observations."""
    j = json.loads(path.read_text(encoding="utf-8"))
    out = []
    for b in j["buckets"]:
        hits = round(b["actual"] * b["n"])
        out += [(b["predicted"], True)] * hits + [(b["predicted"], False)] * (b["n"] - hits)
    return out


def append_history(path: Path, learned_on: date, table, n_obs: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"learned_on": str(learned_on), "table": table, "observations": n_obs}) + "\n")


def read_history(path: Path) -> list[tuple[date, tuple]]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            j = json.loads(line)
            out.append((date.fromisoformat(j["learned_on"]), tuple(tuple(x) for x in j["table"])))
    return out


# ---------------------------------------------------------------------------- 2. drift
def cusum(outcomes, slack: float = 0.25, threshold: float = 4.0) -> dict:
    """Outcomes need .realized_r, .plan['expected_r'], .exit_day (completed plans only)."""
    s, worst, alarm_on = 0.0, 0.0, None
    for o in sorted(outcomes, key=lambda o: o.exit_day):
        s = min(0.0, s + (o.realized_r - o.plan.get("expected_r", 0.0)) + slack)
        worst = min(worst, s)
        if alarm_on is None and s < -threshold:
            alarm_on = o.exit_day
    return {"statistic": round(s, 3), "worst": round(worst, 3), "threshold": -threshold, "alarm_on": alarm_on,
            "alarm": alarm_on is not None}


# ---------------------------------------------------------------------------- 3. expectancy
def bootstrap_expectancy(rs: list[float], n: int = 2000, seed: int = 7) -> dict:
    if len(rs) < 2:
        return {"n": len(rs), "mean": rs[0] if rs else None, "lo90": None, "hi90": None, "verdict": "TOO_FEW_TRADES"}
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(rs) for _ in rs) / len(rs) for _ in range(n))
    lo, hi = means[int(0.05 * n)], means[int(0.95 * n) - 1]
    mean = sum(rs) / len(rs)
    verdict = "POSITIVE" if lo > 0 else "NEGATIVE" if hi < 0 else "UNCLEAR"
    return {"n": len(rs), "mean": round(mean, 4), "lo90": round(lo, 4), "hi90": round(hi, 4), "verdict": verdict}


# ---------------------------------------------------------------------------- 4. champion / challenger
def trials_tried(path: Path) -> int:
    """Distinct challenger variants ever registered in learning/trials.jsonl, retired ones included.

    The Bonferroni count must cover every variant ever tried, not only the ones running today;
    otherwise retiring losers and adding new ideas would quietly loosen the gate.
    """
    if not path.exists():
        return 0
    names = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if row.get("role") == "challenger":
                names.add(row["variant"])
    return len(names)


def compare_variants(curves: dict[str, list], trades: dict[str, int], benchmark: dict, base: str = "lab",
                     min_days: int = 120, min_trades: int = 30, n_tried: int = 0) -> list[dict]:
    from ..agents.challengers import ChallengerSpec, compare
    from ..scorecard import SuccessCriteria

    others = [k for k in curves if k not in (base, "champion")]
    n_tests = max(len(others), n_tried)
    rows = []
    for k in others:
        if len(curves[k]) < 3 or len(curves[base]) < 3:
            rows.append({"variant": k, "decision": "INSUFFICIENT_EVIDENCE", "reasons": ["fewer than 3 sessions"]})
            continue
        c = compare(ChallengerSpec(k, "variant", 0.0, "paper-lab", ""), curves[base], curves[k], trades.get(k, 0),
                    n_tests, benchmark, SuccessCriteria(), min_days=min_days, min_trades=min_trades)
        rows.append({"variant": k, "days": c.days, "trades": c.challenger_trades, "base_return": c.champion_return,
                     "variant_return": c.challenger_return, "p_adjusted": c.p_adjusted,
                     "scorecard": c.scorecard_verdict, "decision": c.decision, "reasons": c.reasons})
    return rows


# ---------------------------------------------------------------------------- 5. meta-labeling
FEATURES = ("reward_risk", "p_target", "p_stop", "expected_r", "risk_fraction", "atr_pct", "structure")


def features(plan: dict) -> list[float]:
    return [float(plan.get("reward_risk", 0)), float(plan.get("p_target", 0)), float(plan.get("p_stop", 0)),
            float(plan.get("expected_r", 0)), float(plan.get("risk_fraction", 0)) * 100,
            float(plan.get("atr", 0)) / float(plan.get("entry", 1) or 1) * 100,
            1.0 if plan.get("target_kind") == "STRUCTURE" else 0.0]


def _auc(scores: list[float], labels: list[int]) -> float | None:
    pos = [s for s, y in zip(scores, labels) if y]
    neg = [s for s, y in zip(scores, labels) if not y]
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


@dataclass
class MetaLabeler:
    min_samples: int = 200
    folds: int = 5
    l2: float = 1.0
    steps: int = 400
    lr: float = 0.1

    def _train(self, X, y):
        k = len(X[0])
        mu = [sum(r[j] for r in X) / len(X) for j in range(k)]
        sd = [math.sqrt(sum((r[j] - mu[j]) ** 2 for r in X) / len(X)) or 1.0 for j in range(k)]
        Z = [[(r[j] - mu[j]) / sd[j] for j in range(k)] for r in X]
        w, b = [0.0] * k, 0.0
        for _ in range(self.steps):
            gw, gb = [self.l2 * x / len(Z) for x in w], 0.0
            for z, t in zip(Z, y):
                p = 1 / (1 + math.exp(-max(-30, min(30, b + sum(a * c for a, c in zip(w, z))))))
                for j in range(k):
                    gw[j] += (p - t) * z[j] / len(Z)
                gb += (p - t) / len(Z)
            w = [a - self.lr * g for a, g in zip(w, gw)]
            b -= self.lr * gb
        return lambda r: 1 / (1 + math.exp(-max(-30, min(30, b + sum(a * (r[j] - mu[j]) / sd[j] for j, a in enumerate(w))))))

    def evaluate(self, outcomes) -> dict:
        """Purged walk-forward: train on plans that EXITED before the test fold's first ENTRY."""
        done = sorted([o for o in outcomes if o.reason != "OPEN_AT_END"], key=lambda o: o.entry_day)
        if len(done) < self.min_samples:
            return {"status": "INSUFFICIENT_DATA", "n": len(done), "needed": self.min_samples}
        size = len(done) // (self.folds + 1)
        aucs = []
        for f in range(1, self.folds + 1):
            test = done[f * size:(f + 1) * size]
            first_entry = test[0].entry_day
            train = [o for o in done[:f * size] if o.exit_day < first_entry]  # purge overlapping trades
            ys = [int(o.realized_r > 0) for o in train]
            if len(set(ys)) < 2 or not test:
                continue
            model = self._train([features(o.plan) for o in train], ys)
            a = _auc([model(features(o.plan)) for o in test], [int(o.realized_r > 0) for o in test])
            if a is not None:
                aucs.append(a)
        mean = sum(aucs) / len(aucs) if aucs else None
        useful = mean is not None and len(aucs) >= 3 and min(aucs) > 0.5 and mean > 0.55
        return {"status": "EVALUATED", "n": len(done), "fold_auc": [round(a, 3) for a in aucs],
                "mean_auc": None if mean is None else round(mean, 3),
                "verdict": "MAY_HELP (owner review)" if useful else "NO_BETTER_THAN_COIN_FLIP"}


# ---------------------------------------------------------------------------- 6. execution gap
def execution_gap(rows: list[dict]) -> dict:
    """rows: {'model_px', 'broker_px', 'side', 'filled'} for mirrored orders."""
    filled = [r for r in rows if r.get("filled") and r.get("broker_px") and r.get("model_px")]
    slip = [((r["broker_px"] - r["model_px"]) / r["model_px"] * 1e4) * (1 if r["side"] == "BUY" else -1) for r in filled]
    return {"orders": len(rows), "filled": len(filled), "unfilled_rate": (1 - len(filled) / len(rows)) if rows else None,
            "avg_adverse_slippage_bps": round(sum(slip) / len(slip), 2) if slip else None}
