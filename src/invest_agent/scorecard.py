"""Owner's success criteria (adopted 2026-10-30), evaluated from equity curves.

A strategy "looks good" only if ALL hold over an evaluation of at least
``min_months`` months (paper first, then small live):
1. Beats a passive benchmark (holding a broad index ETF) after costs, measured
   by time-weighted return so deposits don't count as performance.
2. No calendar month worse than ``max_monthly_loss`` (10%).
3. Never more than ``max_drawdown`` (15%) below its peak.
4. Live results resemble paper results: annualised live return no more than
   ``max_live_paper_gap`` (5 points) below paper over the same period.

Statistics use floats (reporting only).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from .config import load_toml
from .money import ZERO, to_decimal
from .performance import max_drawdown, twr_index


@dataclass(frozen=True)
class SuccessCriteria:
    min_months: int = 6
    max_monthly_loss: float = 0.10
    max_drawdown: float = 0.15
    max_live_paper_gap: float = 0.05
    benchmark: str = "broad index ETF (to be chosen)"


@dataclass
class CriterionResult:
    name: str
    passed: bool | None  # None = not yet measurable
    measured: str
    limit: str


@dataclass
class Scorecard:
    months: int
    results: list[CriterionResult] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        if any(r.passed is False for r in self.results):
            return "LOOKS_BAD"
        if any(r.passed is None for r in self.results):
            return "NOT_YET_MEASURABLE"
        return "LOOKS_GOOD"


def load_criteria(path: str | Path) -> SuccessCriteria:
    r = load_toml(path).get("success_criteria", {})
    return SuccessCriteria(int(r.get("min_months", 6)), float(to_decimal(r.get("max_monthly_loss", "0.10"))),
                           float(to_decimal(r.get("max_drawdown", "0.15"))),
                           float(to_decimal(r.get("max_live_paper_gap", "0.05"))),
                           r.get("benchmark", "broad index ETF (to be chosen)"))


def _monthly_returns(dates: list[date], idx: list[float]) -> dict[str, float]:
    out, start, last = {}, {}, {}
    for d, v in zip(dates, idx):
        k = f"{d:%Y-%m}"
        start.setdefault(k, v)
        last[k] = v
    keys = sorted(last)
    prev_end = None
    for k in keys:
        base = prev_end if prev_end is not None else start[k]
        out[k] = last[k] / base - 1 if base else 0.0
        prev_end = last[k]
    return out


def _annualised(idx: list[float], days: int) -> float:
    yrs = max(days / 365.25, 1e-9)
    return (idx[-1] / idx[0]) ** (1 / yrs) - 1 if idx and idx[0] > 0 else 0.0


def evaluate(c: SuccessCriteria, dates: list[date], values: list[Decimal], flows: list[Decimal],
             benchmark_values: list[Decimal], paper_values: list[Decimal] | None = None) -> Scorecard:
    if not (len(dates) == len(values) == len(flows) == len(benchmark_values)):
        raise ValueError("series must align")
    idx = twr_index(values, flows)
    bidx = twr_index(benchmark_values, [ZERO] * len(benchmark_values))
    monthly = _monthly_returns(dates, idx)
    months = len(monthly)
    sc = Scorecard(months)
    span = (dates[-1] - dates[0]).days if dates else 0
    enough = months >= c.min_months
    ann, bann = _annualised(idx, span), _annualised(bidx, span)
    sc.results.append(CriterionResult("beats benchmark after costs", (ann > bann) if enough else None,
                                      f"{ann:+.1%}/yr vs {bann:+.1%}/yr ({months} months)",
                                      f"> benchmark over >= {c.min_months} months"))
    worst_m = min(monthly.values(), default=0.0)
    sc.results.append(CriterionResult("no month worse than limit", worst_m > -c.max_monthly_loss,
                                      f"worst month {worst_m:+.1%}", f"> -{c.max_monthly_loss:.0%}"))
    mdd = max_drawdown(idx)
    sc.results.append(CriterionResult("drawdown within limit", mdd < c.max_drawdown, f"{mdd:.1%}",
                                      f"< {c.max_drawdown:.0%}"))
    if paper_values is None:
        sc.results.append(CriterionResult("live matches paper", None, "no live period yet",
                                          f"gap < {c.max_live_paper_gap:.0%}/yr"))
    else:
        pann = _annualised(twr_index(paper_values, [ZERO] * len(paper_values)), span)
        gap = pann - ann
        sc.results.append(CriterionResult("live matches paper", gap <= c.max_live_paper_gap if enough else None,
                                          f"live {ann:+.1%}/yr vs paper {pann:+.1%}/yr",
                                          f"gap <= {c.max_live_paper_gap:.0%}/yr"))
    return sc
