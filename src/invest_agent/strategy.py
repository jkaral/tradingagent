"""Baseline low-turnover allocation maintenance.

Definitions (all values in the account base currency unless noted):
    V   = sum of position values + cash
    w_i = v_i / V          current weight
    t_i = policy target    (user supplied; never invented here)
    d_i = w_i - t_i        weight deviation

Procedure (one scheduled review):
1. Sales are considered only when the policy allows rebalancing sales AND an
   instrument's deviation is outside the configured band. Sales bring the
   weight back to target, limited to holding-period-eligible, unreserved quantity.
2. Deployable cash = available base-currency cash - max(cash_reserve_min, cash_target * V).
   It is distributed in proportion to positive target-value shortfalls
   s_i = max(0, t_i*V - v_i), each allocation capped at s_i.
3. Quantities are rounded DOWN to the instrument's increment using the
   worst-case (limit) price including estimated fees and FX cost, so the cash
   needed never exceeds the allocation. Residual cash stays unspent.
4. Orders below ``min_order_notional`` are dropped; orders above
   ``max_order_notional`` are reduced to it (a single smaller order; never split).
5. Sale proceeds are not re-deployed in the same review: they are deployed at
   the next review once settled cash is reported.

The bands and thresholds are portfolio-management choices made by the user.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from .costs import BPS, CostModel
from .lots import OperationalLot, eligible_sell_quantity
from .marketdata import PriceBook
from .money import ONE, ZERO, round_down_to_increment, round_up_to_increment, safe_div
from .portfolio import PortfolioState, Valuation
from .schemas import Instrument, InvestmentPolicy, OrderType, Side

STRATEGY_NAME = "baseline_band_cash_first_v1"


@dataclass(frozen=True)
class PlannedTrade:
    instrument_id: str
    side: Side
    quantity: Decimal
    order_type: OrderType
    limit_price: Decimal | None
    reference_price: Decimal
    reference_price_at: datetime
    currency: str
    est_notional: Decimal  # instrument ccy, at limit price
    est_fees: Decimal  # instrument ccy
    est_fx_cost_base: Decimal
    est_notional_base: Decimal  # incl. fees and FX cost for buys; net for sells
    reason: str


@dataclass
class StrategyResult:
    trades: list[PlannedTrade] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    no_action_reason: str | None = None
    deployable_cash: Decimal = ZERO
    post_trade_weights: dict[str, Decimal] = field(default_factory=dict)
    post_trade_cash_base: Decimal = ZERO


def outside_band(d: Decimal, target: Decimal, policy: InvestmentPolicy) -> bool:
    if policy.rebalance_band_abs is not None and abs(d) > policy.rebalance_band_abs:
        return True
    if policy.rebalance_band_rel is not None and target > ZERO:
        return abs(d) / target > policy.rebalance_band_rel
    return False


def _limit_price(ref: Decimal, side: Side, inst: Instrument, policy: InvestmentPolicy) -> Decimal:
    tol = policy.limit_price_tolerance_bps / BPS
    if side is Side.BUY:
        return round_down_to_increment(ref * (ONE + tol), inst.tick_size)
    return round_up_to_increment(ref * (ONE - tol), inst.tick_size)


def _order_type(inst: Instrument, policy: InvestmentPolicy, fractional: bool) -> OrderType:
    if OrderType.LIMIT in policy.allowed_order_types and (not fractional or OrderType.LIMIT in inst.fractional_order_types):
        return OrderType.LIMIT
    return OrderType.MARKET


def plan(
    *,
    state: PortfolioState,
    valuation: Valuation,
    instruments: dict[str, Instrument],
    policy: InvestmentPolicy,
    prices: PriceBook,
    lots: list[OperationalLot],
    costs: CostModel,
    decision_time: datetime,
) -> StrategyResult:
    res = StrategyResult()
    if not valuation.valid:
        res.no_action_reason = "INVALID_VALUATION:" + ",".join(valuation.problems)
        return res
    base = valuation.base_currency
    V = valuation.total
    devs = valuation.deviation(policy.targets)
    sale_date = decision_time.date()

    # Holdings outside the approved universe are never silently traded.
    for iid in sorted(valuation.values):
        if iid not in policy.targets:
            res.notes.append(f"HELD_OUTSIDE_APPROVED_UNIVERSE:{iid} - review manually; no automatic sale")

    # ---- 1. Sales (only if the policy allows and the band is breached) ----
    if policy.allow_rebalancing_sales:
        for iid, t in sorted(policy.targets.items()):
            d = devs.get(iid, ZERO)
            if d <= ZERO or not outside_band(d, t, policy):
                continue
            inst = instruments[iid]
            obs = prices.latest(iid, decision_time)
            fx = prices.fx_rate(inst.currency, base, decision_time)
            if obs is None or fx is None:
                res.notes.append(f"SKIP_SELL_NO_PRICE:{iid}")
                continue
            holding = state.holdings.get(iid)
            available = holding.available_quantity if holding else ZERO
            eligible = min(available, eligible_sell_quantity(lots, iid, sale_date, policy.min_holding_days))
            if eligible < available:
                res.notes.append(f"HOLDING_PERIOD_LIMITS_SALE:{iid} eligible={eligible} available={available}")
            excess_base = d * V
            limit = _limit_price(obs.close, Side.SELL, inst, policy)
            qty = round_down_to_increment(excess_base / (obs.close * fx), inst.quantity_increment)
            qty = min(qty, round_down_to_increment(eligible, inst.quantity_increment))
            if policy.max_order_notional is not None and qty * obs.close * fx > policy.max_order_notional:
                qty = round_down_to_increment(policy.max_order_notional / (obs.close * fx), inst.quantity_increment)
                res.notes.append(f"SELL_REDUCED_TO_MAX_ORDER_NOTIONAL:{iid}")
            if qty <= ZERO:
                continue
            notional = qty * limit
            if notional * fx < policy.min_order_notional:
                res.notes.append(f"SELL_BELOW_MIN_ORDER_NOTIONAL:{iid}")
                continue
            fees = costs.commission(inst.currency)
            fx_cost = costs.fx_cost(notional * fx, inst.currency, base)
            res.trades.append(PlannedTrade(
                instrument_id=iid, side=Side.SELL, quantity=qty,
                order_type=_order_type(inst, policy, qty % 1 != 0), limit_price=limit,
                reference_price=obs.close, reference_price_at=obs.observed_at, currency=inst.currency,
                est_notional=notional, est_fees=fees, est_fx_cost_base=fx_cost,
                est_notional_base=notional * fx - fees * fx - fx_cost,
                reason=f"weight {valuation.weights.get(iid, ZERO):.4f} exceeds target {t} beyond band; "
                       f"sell toward target",
            ))

    # ---- 2. Buys from available cash ----
    reserve = max(policy.cash_reserve_min, policy.cash_target * V)
    deployable = state.available_cash(base) - reserve
    res.deployable_cash = max(deployable, ZERO)
    shortfalls = {
        iid: t * V - valuation.values.get(iid, ZERO)
        for iid, t in sorted(policy.targets.items())
        if t * V - valuation.values.get(iid, ZERO) > ZERO
    }
    total_short = sum(shortfalls.values(), ZERO)
    if deployable >= policy.min_order_notional and total_short > ZERO:
        for iid, s in shortfalls.items():
            alloc = min(s, deployable * s / total_short)
            inst = instruments[iid]
            obs = prices.latest(iid, decision_time)
            fx = prices.fx_rate(inst.currency, base, decision_time)
            if obs is None or fx is None:
                res.notes.append(f"SKIP_BUY_NO_PRICE:{iid}")
                continue
            if policy.max_order_notional is not None and alloc > policy.max_order_notional:
                alloc = policy.max_order_notional
                res.notes.append(f"BUY_REDUCED_TO_MAX_ORDER_NOTIONAL:{iid}")
            limit = _limit_price(obs.close, Side.BUY, inst, policy)
            fees_base = costs.commission(inst.currency) * fx
            fx_mult = ONE + (costs.fx_cost_bps / BPS if inst.currency != base else ZERO)
            unit_cost_base = limit * fx * fx_mult
            budget = alloc - fees_base
            if budget <= ZERO:
                continue
            qty = round_down_to_increment(budget / unit_cost_base, inst.quantity_increment)
            if qty <= ZERO:
                res.notes.append(f"BUY_ROUNDS_TO_ZERO:{iid} alloc={alloc:.2f}")
                continue
            notional = qty * limit
            if notional * fx < policy.min_order_notional:
                res.notes.append(f"BUY_BELOW_MIN_ORDER_NOTIONAL:{iid}")
                continue
            fx_cost = costs.fx_cost(notional * fx, inst.currency, base)
            res.trades.append(PlannedTrade(
                instrument_id=iid, side=Side.BUY, quantity=qty,
                order_type=_order_type(inst, policy, qty % 1 != 0), limit_price=limit,
                reference_price=obs.close, reference_price_at=obs.observed_at, currency=inst.currency,
                est_notional=notional, est_fees=costs.commission(inst.currency), est_fx_cost_base=fx_cost,
                est_notional_base=notional * fx + fees_base + fx_cost,
                reason=f"underweight: shortfall {s:.2f} {base}; allocated {alloc:.2f} of deployable cash",
            ))
    elif total_short > ZERO:
        res.notes.append(f"DEPLOYABLE_CASH_BELOW_MIN_ORDER:{max(deployable, ZERO):.2f}")

    # ---- 3. Recompute exposure after rounding and estimated costs ----
    post_values = dict(valuation.values)
    post_cash = valuation.cash_base
    for tr in res.trades:
        fx = prices.fx_rate(tr.currency, base, decision_time) or ONE
        delta = tr.quantity * tr.reference_price * fx
        if tr.side is Side.BUY:
            post_values[tr.instrument_id] = post_values.get(tr.instrument_id, ZERO) + delta
            post_cash -= tr.est_notional_base
        else:
            post_values[tr.instrument_id] = post_values.get(tr.instrument_id, ZERO) - delta
            # Proceeds are not redeployed this review, but they do count toward value.
            post_cash += tr.est_notional_base
    post_total = sum(post_values.values(), ZERO) + post_cash
    res.post_trade_weights = {k: safe_div(v, post_total) or ZERO for k, v in post_values.items()}
    res.post_trade_cash_base = post_cash
    if not res.trades:
        res.no_action_reason = "WITHIN_POLICY_NO_TRADE_REQUIRED" if not res.notes else "NO_ELIGIBLE_TRADE"
    return res
