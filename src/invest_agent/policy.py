"""Deterministic policy and risk checks.

Every check returns a ``CheckResult`` with a reason code, the measured value,
the applicable limit and the outcome. Results are combined: any BLOCK blocks;
otherwise any REVIEW_REQUIRED requires review; otherwise ALLOW.

These checks implement the user's own investment policy and operational
safety rules. They are not tax determinations; nothing here is "CRA approved"
or "tax safe".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from .broker.base import Capability, CapabilityStatus
from .costs import BPS
from .lots import OperationalLot, eligible_sell_quantity
from .marketdata import PriceBook
from .money import ZERO, is_multiple_of
from .schemas import (
    AccountProfile,
    AccountType,
    Approval,
    AssetClass,
    CheckResult,
    Instrument,
    InvestmentPolicy,
    OperationalMode,
    OrderType,
    Outcome,
    PolicyDecision,
    ReconStatus,
    Side,
)

ALLOWED_ASSET_CLASSES_HARD = frozenset({AssetClass.ETF, AssetClass.EQUITY})
SUPPORTED_ACCOUNT_TYPES = frozenset(
    {AccountType.TFSA, AccountType.FHSA, AccountType.RRSP, AccountType.RRIF, AccountType.NON_REGISTERED}
)


@dataclass(frozen=True)
class ActivityRecord:
    """A submitted order counted toward rolling limits (incl. pending/partial)."""

    trade_date: date
    side: Side
    notional_base: Decimal


@dataclass
class AccountContext:
    account: AccountProfile
    policy: InvestmentPolicy
    active_policy_version: str
    active_policy_hash: str
    recon_status: ReconStatus
    kill_switch: bool
    paused_reason: str | None
    now: datetime
    drawdown: Decimal | None = None  # time-weighted drawdown from peak, fraction
    broker_capabilities: dict[Capability, CapabilityStatus] = field(default_factory=dict)


@dataclass
class ProposalContext:
    instrument: Instrument | None
    side: Side
    quantity: Decimal
    order_type: OrderType
    limit_price: Decimal | None
    est_notional_base: Decimal
    available_cash_base: Decimal  # after reservations for open orders
    cash_reserve_required: Decimal
    available_quantity: Decimal  # after reservations for open orders
    lots: list[OperationalLot]
    post_trade_weight: Decimal
    recent_activity: list[ActivityRecord]  # includes open/partially-filled orders
    mean_portfolio_value_base: Decimal | None
    prices: PriceBook
    base_currency: str
    approval: Approval | None = None
    proposal_hash: str | None = None
    proposal_policy_version: str | None = None
    proposal_expires_at: datetime | None = None
    require_approval: bool = False


def _r(code: str, outcome: Outcome, measured=None, limit=None, message: str = "") -> CheckResult:
    return CheckResult(
        code=code, outcome=outcome,
        measured=None if measured is None else str(measured),
        limit=None if limit is None else str(limit),
        message=message,
    )


# ---------------------------------------------------------------------------
# Account-level checks (run before any proposal is generated or submitted)
# ---------------------------------------------------------------------------


def account_checks(ctx: AccountContext, *, for_live_submission: bool = False) -> list[CheckResult]:
    p, a = ctx.policy, ctx.account
    out: list[CheckResult] = []
    if a.account_type not in SUPPORTED_ACCOUNT_TYPES:
        out.append(_r("UNKNOWN_ACCOUNT_TYPE", Outcome.BLOCK, a.account_type.value, "one of TFSA/FHSA/RRSP/RRIF/NON_REGISTERED"))
    if ctx.kill_switch:
        out.append(_r("KILL_SWITCH_ACTIVE", Outcome.BLOCK, "on", "off", "New submissions are blocked."))
    if ctx.paused_reason:
        out.append(_r("SYSTEM_PAUSED", Outcome.BLOCK, ctx.paused_reason, "running"))
    if p.version != ctx.active_policy_version or p.content_hash != ctx.active_policy_hash:
        out.append(_r("POLICY_MISMATCH", Outcome.BLOCK, p.version, ctx.active_policy_version))
    if a.policy_version != ctx.active_policy_version:
        out.append(_r("ACCOUNT_POLICY_MISMATCH", Outcome.BLOCK, a.policy_version, ctx.active_policy_version))
    if p.approved_at is None:
        out.append(_r("POLICY_NOT_APPROVED", Outcome.REVIEW_REQUIRED, None, "approved_at set",
                      "Policy has not been approved by the user; proposals are informational."))
    if ctx.recon_status not in (ReconStatus.RECONCILED, ReconStatus.BASELINE):
        out.append(_r("UNRECONCILED_POSITIONS", Outcome.BLOCK, ctx.recon_status.value, "RECONCILED"))
    elif ctx.recon_status is ReconStatus.BASELINE:
        out.append(_r("BASELINE_ONLY_RECONCILIATION", Outcome.REVIEW_REQUIRED, "BASELINE", "RECONCILED",
                      "First import: nothing to compare against; verify holdings by eye."))
    if p.drawdown_review_threshold is not None and ctx.drawdown is not None and ctx.drawdown > p.drawdown_review_threshold:
        out.append(_r("DRAWDOWN_REVIEW_PAUSE", Outcome.BLOCK, f"{ctx.drawdown:.4f}", p.drawdown_review_threshold,
                      "New proposals paused pending your review. No liquidation is triggered."))
    disallowed = set(a.permitted_asset_classes) - ALLOWED_ASSET_CLASSES_HARD
    if disallowed:
        out.append(_r("ACCOUNT_PERMITS_EXCLUDED_ASSET_CLASS", Outcome.BLOCK, sorted(x.value for x in disallowed), "ETF/EQUITY only"))
    if for_live_submission or a.mode is OperationalMode.LIVE:
        out.extend(live_activation_checks(ctx))
    return out


def live_activation_checks(ctx: AccountContext) -> list[CheckResult]:
    out = []
    if ctx.account.broker_permission_evidence is None:
        out.append(_r("UNVERIFIED_INTEGRATION_PERMISSION", Outcome.BLOCK, "none", "documented broker authorisation"))
    submit = ctx.broker_capabilities.get(Capability.SUBMIT_ORDER, CapabilityStatus.UNSUPPORTED)
    if submit is not CapabilityStatus.SUPPORTED_AUTHORIZED:
        out.append(_r("BROKER_SUBMIT_NOT_AUTHORIZED", Outcome.BLOCK, submit.value, CapabilityStatus.SUPPORTED_AUTHORIZED.value))
    missing = ctx.policy.missing_for_live()
    if missing:
        out.append(_r("POLICY_INCOMPLETE_FOR_LIVE", Outcome.BLOCK, ",".join(missing), "all required limits set"))
    if ctx.account.hypothetical:
        out.append(_r("HYPOTHETICAL_ACCOUNT", Outcome.BLOCK, "hypothetical", "real, user-confirmed account"))
    return out


# ---------------------------------------------------------------------------
# Proposal-level checks
# ---------------------------------------------------------------------------


def proposal_checks(actx: AccountContext, pctx: ProposalContext) -> list[CheckResult]:
    p = actx.policy
    out: list[CheckResult] = []
    inst = pctx.instrument
    now = actx.now
    if inst is None:
        return [_r("UNKNOWN_INSTRUMENT", Outcome.BLOCK)]

    # Universe, asset class, strategy
    if inst.instrument_id not in p.targets:
        out.append(_r("UNAPPROVED_SECURITY", Outcome.BLOCK, inst.instrument_id, "policy.targets"))
    if inst.asset_class not in actx.account.permitted_asset_classes or inst.asset_class not in ALLOWED_ASSET_CLASSES_HARD:
        out.append(_r("ASSET_CLASS_NOT_PERMITTED", Outcome.BLOCK, inst.asset_class.value,
                      sorted(x.value for x in actx.account.permitted_asset_classes)))
    for restriction in inst.restrictions:
        out.append(_r("INSTRUMENT_RESTRICTED", Outcome.BLOCK, restriction, "no restrictions"))
    if pctx.order_type not in p.allowed_order_types:
        out.append(_r("ORDER_TYPE_NOT_ALLOWED", Outcome.BLOCK, pctx.order_type.value, sorted(t.value for t in p.allowed_order_types)))

    # Increments
    if pctx.quantity <= ZERO:
        out.append(_r("NON_POSITIVE_QUANTITY", Outcome.BLOCK, pctx.quantity, "> 0"))
    elif not is_multiple_of(pctx.quantity, inst.quantity_increment):
        out.append(_r("UNSUPPORTED_QUANTITY_INCREMENT", Outcome.BLOCK, pctx.quantity, inst.quantity_increment))
    if pctx.quantity % 1 != 0 and pctx.order_type not in inst.fractional_order_types:
        out.append(_r("FRACTIONAL_NOT_SUPPORTED_FOR_ORDER_TYPE", Outcome.BLOCK, pctx.order_type.value,
                      sorted(t.value for t in inst.fractional_order_types)))
    if pctx.order_type is OrderType.LIMIT:
        if pctx.limit_price is None:
            out.append(_r("MISSING_LIMIT_PRICE", Outcome.BLOCK))
        elif not is_multiple_of(pctx.limit_price, inst.tick_size):
            out.append(_r("UNSUPPORTED_PRICE_INCREMENT", Outcome.BLOCK, pctx.limit_price, inst.tick_size))

    # Data freshness and quality
    obs = pctx.prices.latest(inst.instrument_id, now)
    if obs is None:
        out.append(_r("MISSING_PRICE", Outcome.BLOCK, None, "observation available"))
    else:
        if p.max_price_age_hours is None:
            out.append(_r("PRICE_AGE_LIMIT_UNSET", Outcome.REVIEW_REQUIRED, None, "max_price_age_hours"))
        else:
            age_h = Decimal(str((now - obs.observed_at).total_seconds())) / Decimal(3600)
            if age_h > p.max_price_age_hours:
                out.append(_r("STALE_PRICE", Outcome.BLOCK, f"{age_h:.1f}h", f"{p.max_price_age_hours}h"))
        if p.max_spread_bps is not None:
            if obs.bid is None or obs.ask is None:
                out.append(_r("SPREAD_UNKNOWN", Outcome.REVIEW_REQUIRED, None, f"{p.max_spread_bps}bps",
                              "No bid/ask in data; check the live quote before entering."))
            else:
                mid = (obs.bid + obs.ask) / 2
                spread_bps = (obs.ask - obs.bid) / mid * BPS
                if spread_bps > p.max_spread_bps:
                    out.append(_r("SPREAD_TOO_WIDE", Outcome.BLOCK, f"{spread_bps:.1f}bps", f"{p.max_spread_bps}bps"))
        if p.min_avg_daily_volume is not None:
            hist = [o.volume for o in pctx.prices.history(inst.instrument_id, now)[-20:] if o.volume is not None]
            if not hist:
                out.append(_r("LIQUIDITY_UNKNOWN", Outcome.REVIEW_REQUIRED, None, p.min_avg_daily_volume))
            else:
                adv = sum(hist, ZERO) / len(hist)
                if adv < p.min_avg_daily_volume:
                    out.append(_r("LOW_LIQUIDITY", Outcome.BLOCK, f"{adv:.0f}", p.min_avg_daily_volume))
    if inst.currency != pctx.base_currency:
        fx_at = pctx.prices.fx_observed_at(inst.currency, pctx.base_currency, now)
        if fx_at is None:
            out.append(_r("MISSING_FX", Outcome.BLOCK, None, f"{inst.currency}->{pctx.base_currency}"))
        elif p.max_fx_age_hours is not None:
            fx_age = Decimal(str((now - fx_at).total_seconds())) / Decimal(3600)
            if fx_age > p.max_fx_age_hours:
                out.append(_r("STALE_FX", Outcome.BLOCK, f"{fx_age:.1f}h", f"{p.max_fx_age_hours}h"))

    # Order size
    if p.max_order_notional is not None and pctx.est_notional_base > p.max_order_notional:
        out.append(_r("ORDER_NOTIONAL_EXCEEDS_MAX", Outcome.BLOCK, f"{pctx.est_notional_base:.2f}", p.max_order_notional))
    if pctx.est_notional_base < p.min_order_notional:
        out.append(_r("ORDER_NOTIONAL_BELOW_MIN", Outcome.BLOCK, f"{pctx.est_notional_base:.2f}", p.min_order_notional))

    # Cash / holdings capacity (reservations for open orders already deducted)
    if pctx.side is Side.BUY:
        spendable = pctx.available_cash_base - pctx.cash_reserve_required
        if pctx.est_notional_base > spendable:
            out.append(_r("INSUFFICIENT_AVAILABLE_CASH", Outcome.BLOCK, f"{pctx.est_notional_base:.2f}",
                          f"{max(spendable, ZERO):.2f} (after reserve {pctx.cash_reserve_required:.2f} and open-order reservations)"))
        hi = p.max_weight.get(inst.instrument_id)
        if hi is not None and pctx.post_trade_weight > hi:
            out.append(_r("EXCESS_CONCENTRATION", Outcome.BLOCK, f"{pctx.post_trade_weight:.4f}", hi))
    else:
        if pctx.quantity > pctx.available_quantity:
            out.append(_r("SELL_EXCEEDS_AVAILABLE_HOLDINGS", Outcome.BLOCK, pctx.quantity, pctx.available_quantity))
        if p.min_holding_days is not None:
            eligible = eligible_sell_quantity(pctx.lots, inst.instrument_id, now.date(), p.min_holding_days)
            if pctx.quantity > eligible:
                out.append(_r("HOLDING_PERIOD_RESTRICTION", Outcome.BLOCK, pctx.quantity,
                              f"{eligible} eligible after {p.min_holding_days} calendar days (operational rule)"))
        lo = p.min_weight.get(inst.instrument_id)
        if lo is not None and pctx.post_trade_weight < lo:
            out.append(_r("BELOW_MIN_WEIGHT", Outcome.BLOCK, f"{pctx.post_trade_weight:.4f}", lo))
        if not p.allow_rebalancing_sales:
            out.append(_r("SALES_NOT_PERMITTED_BY_POLICY", Outcome.BLOCK, "sell", "allow_rebalancing_sales=false"))

    # Rolling limits; pending and partially-filled orders count toward capacity.
    for lim in p.rolling_limits:
        start = now.date() - timedelta(days=lim.window_days - 1)
        window = [r for r in pctx.recent_activity if r.trade_date >= start]
        if lim.quantity == "ORDER_COUNT":
            measured = Decimal(len(window) + 1)
        elif lim.quantity == "SELL_ORDER_COUNT":
            measured = Decimal(sum(1 for r in window if r.side is Side.SELL) + (1 if pctx.side is Side.SELL else 0))
        else:
            if not pctx.mean_portfolio_value_base:
                out.append(_r("TURNOVER_UNMEASURABLE", Outcome.REVIEW_REQUIRED, None, lim.definition))
                continue
            gross = sum((abs(r.notional_base) for r in window), ZERO) + pctx.est_notional_base
            measured = gross / pctx.mean_portfolio_value_base
        if measured > lim.maximum:
            out.append(_r(f"ROLLING_LIMIT_{lim.quantity}", Outcome.BLOCK, f"{measured:.4f}",
                          f"{lim.maximum} over {lim.window_days}d", lim.definition))

    # Approval (only when the proposal is about to be executed)
    if pctx.require_approval:
        out.extend(approval_checks(actx, pctx))
    return out


def approval_checks(actx: AccountContext, pctx: ProposalContext) -> list[CheckResult]:
    a, now = pctx.approval, actx.now
    if a is None:
        return [_r("MISSING_APPROVAL", Outcome.BLOCK)]
    out = []
    if a.revoked_at is not None:
        out.append(_r("APPROVAL_REVOKED", Outcome.BLOCK, a.revoked_at.isoformat()))
    if now >= a.expires_at:
        out.append(_r("APPROVAL_EXPIRED", Outcome.BLOCK, now.isoformat(), a.expires_at.isoformat()))
    if pctx.proposal_expires_at is not None and now >= pctx.proposal_expires_at:
        out.append(_r("PROPOSAL_EXPIRED", Outcome.BLOCK, now.isoformat(), pctx.proposal_expires_at.isoformat()))
    if pctx.proposal_hash != a.proposal_hash:
        out.append(_r("APPROVAL_HASH_MISMATCH", Outcome.BLOCK, pctx.proposal_hash, a.proposal_hash,
                      "Proposal content changed after approval."))
    if a.policy_version != actx.active_policy_version or pctx.proposal_policy_version != actx.active_policy_version:
        out.append(_r("APPROVAL_POLICY_MISMATCH", Outcome.BLOCK, a.policy_version, actx.active_policy_version,
                      "Policy changed after approval."))
    if pctx.quantity > a.max_quantity:
        out.append(_r("QUANTITY_EXCEEDS_APPROVED", Outcome.BLOCK, pctx.quantity, a.max_quantity))
    if pctx.est_notional_base > a.max_notional:
        out.append(_r("NOTIONAL_EXCEEDS_APPROVED", Outcome.BLOCK, f"{pctx.est_notional_base:.2f}", a.max_notional))
    if a.limit_price_bound is not None and pctx.limit_price is not None:
        if pctx.side is Side.BUY and pctx.limit_price > a.limit_price_bound:
            out.append(_r("LIMIT_ABOVE_APPROVED_BOUND", Outcome.BLOCK, pctx.limit_price, a.limit_price_bound))
        if pctx.side is Side.SELL and pctx.limit_price < a.limit_price_bound:
            out.append(_r("LIMIT_BELOW_APPROVED_BOUND", Outcome.BLOCK, pctx.limit_price, a.limit_price_bound))
    return out


def evaluate(actx: AccountContext, pctx: ProposalContext | None = None, *, for_live_submission: bool = False) -> PolicyDecision:
    checks = account_checks(actx, for_live_submission=for_live_submission)
    if pctx is not None:
        checks += proposal_checks(actx, pctx)
    if not checks:
        checks = [_r("ALL_CHECKS_PASSED", Outcome.ALLOW)]
    return PolicyDecision.combine(checks, actx.active_policy_version)
