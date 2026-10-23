"""Cost model used for planning and simulation.

All values are assumptions supplied by configuration. They are not verified
broker fee schedules; check your own plan's fees before relying on them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from .money import ZERO

BPS = Decimal("10000")


@dataclass(frozen=True)
class CostModel:
    commission_per_order: dict[str, Decimal] = field(default_factory=dict)  # by instrument ccy
    fx_cost_bps: Decimal = Decimal("150")  # ASSUMPTION: conversion cost on non-base trades
    assumed_half_spread_bps: Decimal = Decimal("5")  # used when no bid/ask is available
    slippage_bps: Decimal = Decimal("5")

    def commission(self, currency: str) -> Decimal:
        return self.commission_per_order.get(currency, ZERO)

    def fx_cost(self, notional_base: Decimal, instrument_ccy: str, base_ccy: str) -> Decimal:
        if instrument_ccy == base_ccy:
            return ZERO
        return notional_base * self.fx_cost_bps / BPS
