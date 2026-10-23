"""Performance measurement.

Time-weighted return (TWR): chain-linked sub-period returns that remove the
effect of external cash flows. Convention: an external flow F_t recorded with
valuation V_t is assumed to arrive at the START of sub-period t, so
    r_t = V_t / (V_{t-1} + F_t) - 1.
Money-weighted return (MWR): the annualised internal rate of return of the
external flows plus the ending value (investor's perspective).

Statistics are computed in float and are for reporting only; they never feed
back into ledger arithmetic.
"""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal


def twr_index(values: list[Decimal], flows: list[Decimal]) -> list[float]:
    """Growth-of-1 index. ``flows[i]`` arrives at the start of period i (flows[0] ignored)."""
    if len(values) != len(flows):
        raise ValueError("values and flows must align")
    idx = [1.0]
    for i in range(1, len(values)):
        denom = values[i - 1] + flows[i]
        if denom <= 0:
            idx.append(idx[-1])  # undefined sub-period; carry forward and let caller flag it
            continue
        idx.append(idx[-1] * float(values[i] / denom))
    return idx


def max_drawdown(index: list[float]) -> float:
    peak, mdd = -math.inf, 0.0
    for v in index:
        peak = max(peak, v)
        if peak > 0:
            mdd = max(mdd, 1 - v / peak)
    return mdd


def current_drawdown(index: list[float]) -> float:
    if not index:
        return 0.0
    peak = max(index)
    return 0.0 if peak <= 0 else 1 - index[-1] / peak


def annualised_vol(index: list[float], periods_per_year: int = 252) -> float:
    rets = [index[i] / index[i - 1] - 1 for i in range(1, len(index)) if index[i - 1] > 0]
    if len(rets) < 2:
        return 0.0
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(periods_per_year)


def annualised_return(index: list[float], years: float) -> float:
    if years <= 0 or not index or index[0] <= 0:
        return 0.0
    return (index[-1] / index[0]) ** (1 / years) - 1


def xirr(cashflows: list[tuple[date, float]], lo: float = -0.99, hi: float = 10.0) -> float | None:
    """Annualised IRR by bisection. Investor convention: contributions negative,
    terminal value positive. Returns None if no sign change / no root."""
    if not cashflows:
        return None
    t0 = cashflows[0][0]

    def npv(r: float) -> float:
        return sum(cf / (1 + r) ** ((d - t0).days / 365.25) for d, cf in cashflows)

    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-9:
            return mid
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return (lo + hi) / 2
