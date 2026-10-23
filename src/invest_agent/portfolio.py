"""Portfolio valuation in the base currency, with explicit cash.

``V = sum(v_i) + cash_base``; ``w_i = v_i / V``; ``d_i = w_i - t_i``.
If V is zero, negative or cannot be computed (missing price or FX), the
valuation is marked invalid and no weights are produced.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from .marketdata import PriceBook
from .money import ZERO, safe_div
from .schemas import Instrument


@dataclass(frozen=True)
class Holding:
    instrument_id: str
    quantity: Decimal
    reserved_quantity: Decimal = ZERO

    @property
    def available_quantity(self) -> Decimal:
        return self.quantity - self.reserved_quantity


@dataclass(frozen=True)
class PortfolioState:
    """What we believe the account holds, after reconciliation."""

    account_id: str
    snapshot_id: str
    as_of: datetime
    holdings: dict[str, Holding]
    cash: dict[str, Decimal]  # by currency, settled + available per broker
    reserved_cash: dict[str, Decimal] = field(default_factory=dict)

    def available_cash(self, currency: str) -> Decimal:
        return self.cash.get(currency, ZERO) - self.reserved_cash.get(currency, ZERO)


@dataclass(frozen=True)
class Valuation:
    valid: bool
    base_currency: str
    total: Decimal  # V, base ccy
    cash_base: Decimal
    values: dict[str, Decimal]  # v_i, base ccy
    prices: dict[str, Decimal]  # instrument ccy
    weights: dict[str, Decimal]  # w_i
    cash_weight: Decimal
    problems: tuple[str, ...] = ()

    def deviation(self, targets: dict[str, Decimal]) -> dict[str, Decimal]:
        if not self.valid:
            return {}
        keys = set(targets) | set(self.weights)
        return {k: self.weights.get(k, ZERO) - targets.get(k, ZERO) for k in sorted(keys)}


def value_portfolio(
    state: PortfolioState,
    instruments: dict[str, Instrument],
    prices: PriceBook,
    base_currency: str,
    decision_time: datetime,
) -> Valuation:
    problems: list[str] = []
    values: dict[str, Decimal] = {}
    used_prices: dict[str, Decimal] = {}
    for iid, h in sorted(state.holdings.items()):
        if h.quantity == ZERO:
            continue
        inst = instruments.get(iid)
        if inst is None:
            problems.append(f"UNKNOWN_INSTRUMENT:{iid}")
            continue
        obs = prices.latest(iid, decision_time)
        if obs is None:
            problems.append(f"MISSING_PRICE:{iid}")
            continue
        fx = prices.fx_rate(inst.currency, base_currency, decision_time)
        if fx is None:
            problems.append(f"MISSING_FX:{inst.currency}->{base_currency}")
            continue
        used_prices[iid] = obs.close
        values[iid] = h.quantity * obs.close * fx
    cash_base = ZERO
    for ccy, amt in sorted(state.cash.items()):
        fx = prices.fx_rate(ccy, base_currency, decision_time)
        if fx is None:
            problems.append(f"MISSING_FX:{ccy}->{base_currency}")
            continue
        cash_base += amt * fx
    if any(v < ZERO for v in state.cash.values()):
        problems.append("NEGATIVE_CASH")
    total = sum(values.values(), ZERO) + cash_base
    if total <= ZERO:
        problems.append("NON_POSITIVE_PORTFOLIO_VALUE")
    valid = not problems
    weights: dict[str, Decimal] = {}
    cash_w = ZERO
    if valid:
        weights = {k: safe_div(v, total) or ZERO for k, v in values.items()}
        cash_w = safe_div(cash_base, total) or ZERO
    return Valuation(
        valid=valid,
        base_currency=base_currency,
        total=total,
        cash_base=cash_base,
        values=values,
        prices=used_prices,
        weights=weights,
        cash_weight=cash_w,
        problems=tuple(problems),
    )
