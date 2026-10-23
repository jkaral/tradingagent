"""Versioned, validated boundary schemas.

Conventions
-----------
* Money, prices and quantities are ``Decimal`` (floats rejected at the boundary).
* Every amount carries an explicit ISO currency; weights are fractions in [0, 1].
* All timestamps are timezone-aware and normalised to UTC.
* Instruments are identified by a stable internal ``instrument_id``, never by
  ticker alone.
* ``SCHEMA_VERSION`` is bumped on any breaking change; the database migration
  set is versioned independently (see ``migrations/``).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from .hashing import content_hash
from .money import ONE, ZERO, to_decimal

SCHEMA_VERSION = "1.0"


# ---------------------------------------------------------------------------
# Field types
# ---------------------------------------------------------------------------


def _strict_decimal(v: object) -> Decimal:
    return to_decimal(v)


def _utc(v: datetime) -> datetime:
    if v.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return v.astimezone(UTC)


Dec = Annotated[Decimal, BeforeValidator(_strict_decimal)]
NonNegDec = Annotated[Decimal, BeforeValidator(_strict_decimal), Field(ge=0)]
PosDec = Annotated[Decimal, BeforeValidator(_strict_decimal), Field(gt=0)]
Weight = Annotated[Decimal, BeforeValidator(_strict_decimal), Field(ge=0, le=1)]
UtcDatetime = Annotated[datetime, AfterValidator(_utc)]
Currency = Literal["CAD", "USD"]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_enum_values=False)


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class AccountType(StrEnum):
    TFSA = "TFSA"
    FHSA = "FHSA"
    RRSP = "RRSP"
    RRIF = "RRIF"
    NON_REGISTERED = "NON_REGISTERED"
    UNKNOWN = "UNKNOWN"


class OperationalMode(StrEnum):
    RESEARCH = "RESEARCH"  # analysis only, no proposals
    PAPER = "PAPER"  # simulated execution against the paper broker
    MANUAL = "MANUAL"  # proposals for manual entry by the user
    LIVE = "LIVE"  # requires verified broker permission; currently unreachable


class AssetClass(StrEnum):
    ETF = "ETF"
    EQUITY = "EQUITY"
    CASH = "CASH"
    # Deliberately excluded by default policy: options, futures, crypto,
    # leveraged/inverse funds. They are listed so that they can be *rejected*
    # by name rather than silently accepted.
    LEVERAGED_ETF = "LEVERAGED_ETF"
    INVERSE_ETF = "INVERSE_ETF"
    OPTION = "OPTION"
    CRYPTO = "CRYPTO"


class Side(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    LIMIT = "LIMIT"
    MARKET = "MARKET"


class ReconStatus(StrEnum):
    UNRECONCILED = "UNRECONCILED"
    RECONCILED = "RECONCILED"
    MISMATCH = "MISMATCH"
    BASELINE = "BASELINE"  # first import, nothing to compare against yet


class PriceAdjustment(StrEnum):
    RAW = "RAW"
    SPLIT_ADJUSTED = "SPLIT_ADJUSTED"
    TOTAL_RETURN_ADJUSTED = "TOTAL_RETURN_ADJUSTED"


class CashEntryType(StrEnum):
    CONTRIBUTION = "CONTRIBUTION"
    WITHDRAWAL = "WITHDRAWAL"
    DEPOSIT = "DEPOSIT"  # non-contribution deposit
    BUY = "BUY"
    SELL = "SELL"
    FEE = "FEE"
    DIVIDEND = "DIVIDEND"
    INTEREST = "INTEREST"
    RETURN_OF_CAPITAL = "RETURN_OF_CAPITAL"
    FX_CONVERSION = "FX_CONVERSION"
    TAX_WITHHELD = "TAX_WITHHELD"
    CORRECTION = "CORRECTION"
    OPENING_BALANCE = "OPENING_BALANCE"


class ApprovalMode(StrEnum):
    MANUAL_EACH_PROPOSAL = "MANUAL_EACH_PROPOSAL"


class Outcome(StrEnum):
    ALLOW = "ALLOW"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    BLOCK = "BLOCK"


class OrderState(StrEnum):
    PROPOSED = "PROPOSED"
    VALIDATED = "VALIDATED"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    APPROVED = "APPROVED"
    SUBMITTING = "SUBMITTING"
    SUBMISSION_UNKNOWN = "SUBMISSION_UNKNOWN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCEL_PENDING = "CANCEL_PENDING"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    FROZEN_FOR_REVIEW = "FROZEN_FOR_REVIEW"


TERMINAL_ORDER_STATES = frozenset(
    {OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED, OrderState.EXPIRED}
)


# ---------------------------------------------------------------------------
# Core records
# ---------------------------------------------------------------------------


class AccountProfile(Frozen):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    account_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    owner_pseudonym: str = Field(min_length=1, max_length=64)
    broker: Literal["WEALTHSIMPLE", "PAPER"]
    account_type: AccountType
    base_currency: Currency = "CAD"
    permitted_asset_classes: frozenset[AssetClass] = frozenset({AssetClass.ETF})
    mode: OperationalMode = OperationalMode.PAPER
    broker_permission_evidence: str | None = Field(
        default=None,
        description="Reference to documented broker authorisation for automation. "
        "None means no authorisation has been verified.",
    )
    policy_version: str
    last_reconciled_at: UtcDatetime | None = None
    hypothetical: bool = Field(default=False, description="True for sample/paper portfolios.")


class Instrument(Frozen):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    instrument_id: str = Field(min_length=1, max_length=64)
    broker_instrument_id: str | None = None
    symbol: str
    exchange: str
    currency: Currency
    asset_class: AssetClass
    trading_calendar: str = Field(description="Calendar identifier, e.g. XTSE, XNYS, SIM")
    tick_size: PosDec
    quantity_increment: PosDec
    fractional_order_types: frozenset[OrderType] = frozenset()
    restrictions: tuple[str, ...] = ()
    corporate_action_refs: tuple[str, ...] = ()
    identical_property_key: str | None = Field(
        default=None,
        description="Groups instruments a tax professional confirmed are 'identical "
        "properties' for ACB pooling. Defaults to instrument_id.",
    )

    @property
    def acb_key(self) -> str:
        return self.identical_property_key or self.instrument_id


class MarketObservation(Frozen):
    """One price observation. ``observed_at`` is when it happened;
    ``available_at`` is when a strategy could first have known it."""

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    instrument_id: str
    observed_at: UtcDatetime
    available_at: UtcDatetime
    ingested_at: UtcDatetime
    provider: str
    dataset_version: str
    adjustment: PriceAdjustment = PriceAdjustment.RAW
    currency: Currency
    open: PosDec | None = None
    high: PosDec | None = None
    low: PosDec | None = None
    close: PosDec
    volume: NonNegDec | None = None
    bid: PosDec | None = None
    ask: PosDec | None = None
    quality_flags: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check(self) -> "MarketObservation":
        if self.available_at < self.observed_at:
            raise ValueError("available_at cannot precede observed_at")
        if self.high is not None and self.low is not None and self.high < self.low:
            raise ValueError("high < low")
        if self.bid is not None and self.ask is not None and self.ask < self.bid:
            raise ValueError("ask < bid (crossed quote)")
        return self

    @property
    def content_hash(self) -> str:
        return content_hash(self.model_dump(exclude={"ingested_at"}))


class FxRate(Frozen):
    base: Currency
    quote: Currency
    rate: PosDec = Field(description="Units of quote per 1 unit of base")
    observed_at: UtcDatetime
    available_at: UtcDatetime
    provider: str


class CashLedgerEntry(Frozen):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    entry_id: str
    account_id: str
    currency: Currency
    amount: Dec = Field(description="Signed: positive increases cash")
    entry_type: CashEntryType
    trade_date: date | None = None
    settlement_date: date | None = None
    source_transaction_id: str | None = None
    recon_status: ReconStatus = ReconStatus.UNRECONCILED
    reverses_entry_id: str | None = None


class PositionSnapshot(Frozen):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    snapshot_id: str
    account_id: str
    instrument_id: str
    quantity: NonNegDec
    reserved_quantity: NonNegDec = ZERO
    market_value: NonNegDec | None = None
    valuation_currency: Currency | None = None
    valued_at: UtcDatetime | None = None
    cost_basis_ref: str | None = Field(
        default=None, description="Pointer to the *tax* ACB record; never the operational lot."
    )
    source: Literal["USER_EXPORT", "PAPER_BROKER", "LEDGER_REPLAY", "SAMPLE"]
    recon_status: ReconStatus = ReconStatus.UNRECONCILED

    @model_validator(mode="after")
    def _check(self) -> "PositionSnapshot":
        if self.reserved_quantity > self.quantity:
            raise ValueError("reserved quantity exceeds quantity")
        return self


# ---------------------------------------------------------------------------
# Investment policy
# ---------------------------------------------------------------------------


class RollingLimit(Frozen):
    """A rolling-window limit. Every window is defined explicitly in days and the
    measured quantity is named, so the meaning of the limit is unambiguous."""

    window_days: int = Field(gt=0, le=3660)
    quantity: Literal[
        "ORDER_COUNT",  # count of submitted orders (any side) with trade date in window
        "SELL_ORDER_COUNT",
        "GROSS_TRADED_FRACTION",  # sum(|notional| in base ccy) / mean portfolio value over window
    ]
    maximum: NonNegDec
    definition: str = Field(min_length=10, description="Human-readable definition, shown in reports")


class InvestmentPolicy(Frozen):
    """User-approved policy. These are portfolio-management choices, not CRA
    thresholds and not personalised investment advice."""

    schema_version: Literal["1.0"] = SCHEMA_VERSION
    version: str = Field(min_length=1)
    approved_at: UtcDatetime | None = None
    approved_by: str | None = None
    hypothetical: bool = False

    targets: dict[str, Weight] = Field(description="instrument_id -> target weight of total value")
    cash_target: Weight = ZERO
    min_weight: dict[str, Weight] = Field(default_factory=dict)
    max_weight: dict[str, Weight] = Field(default_factory=dict)
    cash_reserve_min: NonNegDec = Field(description="Minimum cash kept, base currency")

    review_schedule: Literal["MONTHLY", "QUARTERLY"] = "MONTHLY"
    rebalance_band_abs: Weight | None = Field(
        default=None, description="Sell-side rebalancing only when |w - t| exceeds this"
    )
    rebalance_band_rel: Weight | None = Field(
        default=None, description="Optional relative band: |w - t| / t"
    )
    allow_rebalancing_sales: bool = False
    min_order_notional: NonNegDec = Decimal("50")
    max_order_notional: PosDec | None = None

    min_holding_days: int | None = Field(
        default=None,
        ge=0,
        description="Operational rule: calendar days from acquisition trade date of the "
        "matched operational lot to the sale trade date. Lots are matched oldest-first "
        "for THIS RULE ONLY; this is not tax-lot accounting.",
    )
    rolling_limits: tuple[RollingLimit, ...] = ()

    allowed_order_types: frozenset[OrderType] = frozenset({OrderType.LIMIT})
    limit_price_tolerance_bps: NonNegDec = Decimal("25")
    max_spread_bps: PosDec | None = None
    max_price_age_hours: PosDec | None = None
    max_fx_age_hours: PosDec | None = None
    min_avg_daily_volume: NonNegDec | None = None

    drawdown_review_threshold: Weight | None = Field(
        default=None,
        description="Time-weighted drawdown from peak that pauses new proposals and "
        "requests review. It never triggers liquidation.",
    )
    approval_mode: ApprovalMode = ApprovalMode.MANUAL_EACH_PROPOSAL
    approval_ttl_hours: PosDec = Decimal("24")
    proposal_ttl_hours: PosDec = Decimal("72")
    exception_rules: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check(self) -> "InvestmentPolicy":
        total = sum(self.targets.values(), ZERO) + self.cash_target
        if total != ONE:
            raise ValueError(f"target weights plus cash target must equal 1, got {total}")
        for k in list(self.min_weight) + list(self.max_weight):
            if k not in self.targets:
                raise ValueError(f"weight constraint for unapproved instrument {k}")
        for k, t in self.targets.items():
            lo = self.min_weight.get(k, ZERO)
            hi = self.max_weight.get(k, ONE)
            if not lo <= t <= hi:
                raise ValueError(f"target for {k} outside its own min/max constraints")
        if not self.allowed_order_types:
            raise ValueError("at least one order type must be allowed")
        return self

    @property
    def content_hash(self) -> str:
        return content_hash(self.model_dump())

    def missing_for_live(self) -> list[str]:
        """Required limits that are unset. Any entry here blocks live activation."""
        missing = []
        for name in (
            "approved_at",
            "approved_by",
            "rebalance_band_abs",
            "max_order_notional",
            "max_spread_bps",
            "max_price_age_hours",
            "max_fx_age_hours",
            "drawdown_review_threshold",
            "min_holding_days",
        ):
            if getattr(self, name) is None:
                missing.append(name)
        if not self.rolling_limits:
            missing.append("rolling_limits")
        if self.hypothetical:
            missing.append("hypothetical_policy")
        return missing


# ---------------------------------------------------------------------------
# Research, proposals, approvals, orders
# ---------------------------------------------------------------------------


class ResearchEvidence(Frozen):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    evidence_id: str
    source_ref: str = Field(max_length=2000)
    published_at: UtcDatetime | None = None
    retrieved_at: UtcDatetime
    dataset_or_model_version: str | None = None
    claim: str = Field(max_length=4000)
    uncertainty: str = Field(max_length=2000)
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    untrusted: Literal[True] = True


class CheckResult(Frozen):
    code: str
    outcome: Outcome
    measured: str | None = None
    limit: str | None = None
    message: str = ""


class PolicyDecision(Frozen):
    outcome: Outcome
    checks: tuple[CheckResult, ...]
    policy_version: str

    @property
    def reasons(self) -> list[str]:
        return [c.code for c in self.checks if c.outcome is not Outcome.ALLOW]

    @staticmethod
    def combine(checks: list[CheckResult], policy_version: str) -> "PolicyDecision":
        if any(c.outcome is Outcome.BLOCK for c in checks):
            o = Outcome.BLOCK
        elif any(c.outcome is Outcome.REVIEW_REQUIRED for c in checks):
            o = Outcome.REVIEW_REQUIRED
        else:
            o = Outcome.ALLOW
        return PolicyDecision(outcome=o, checks=tuple(checks), policy_version=policy_version)


class TradeProposal(Frozen):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    proposal_id: str
    account_id: str
    review_run_id: str
    portfolio_snapshot_id: str
    policy_version: str
    policy_hash: str
    instrument_id: str
    side: Side
    quantity: PosDec
    currency: Currency
    order_type: OrderType
    limit_price: PosDec | None
    reference_price: PosDec
    reference_price_at: UtcDatetime
    est_notional: PosDec = Field(description="quantity * limit (or reference) price, instrument ccy")
    est_fees: NonNegDec
    est_fx_cost_base: NonNegDec
    est_notional_base: PosDec
    weight_before: Weight
    weight_after_est: Weight
    strategy: str
    reason: str
    evidence_refs: tuple[str, ...] = ()
    decision: PolicyDecision
    created_at: UtcDatetime
    expires_at: UtcDatetime

    @model_validator(mode="after")
    def _check(self) -> "TradeProposal":
        if self.order_type is OrderType.LIMIT and self.limit_price is None:
            raise ValueError("limit order requires a limit price")
        if self.expires_at <= self.created_at:
            raise ValueError("proposal expiry must be after creation")
        return self

    def material_content(self) -> dict:
        """Fields whose change invalidates an approval."""
        return self.model_dump(
            include={
                "proposal_id",
                "account_id",
                "portfolio_snapshot_id",
                "policy_version",
                "policy_hash",
                "instrument_id",
                "side",
                "quantity",
                "currency",
                "order_type",
                "limit_price",
                "est_notional",
                "expires_at",
            }
        )

    @property
    def content_hash(self) -> str:
        return content_hash(self.material_content())


class Approval(Frozen):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    approval_id: str
    proposal_id: str
    proposal_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_version: str
    approved_by: str
    approved_at: UtcDatetime
    expires_at: UtcDatetime
    max_quantity: PosDec
    limit_price_bound: PosDec | None = Field(
        default=None, description="Max price for buys / min price for sells"
    )
    max_notional: PosDec
    revoked_at: UtcDatetime | None = None


class Fill(Frozen):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    fill_id: str
    order_id: str
    broker_fill_id: str | None = None
    quantity: PosDec
    price: PosDec
    currency: Currency
    fees: NonNegDec = ZERO
    fx_rate_to_base: PosDec | None = None
    filled_at: UtcDatetime
    recon_status: ReconStatus = ReconStatus.UNRECONCILED


class AuditEvent(Frozen):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    event_id: str
    correlation_id: str
    actor: str
    event_type: str
    occurred_at: UtcDatetime
    input_refs: tuple[str, ...] = ()
    output_refs: tuple[str, ...] = ()
    policy_version: str | None = None
    software_version: str
    reasons: tuple[str, ...] = ()
    payload: dict = Field(default_factory=dict)
    prev_hash: str | None = None
