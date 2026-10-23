"""Broker interface with explicit capability discovery.

Callers must check ``capabilities()`` before using a method. Unsupported
methods raise ``BrokerCapabilityError``; they never silently no-op.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from ..schemas import OrderType, Side


class Capability(StrEnum):
    AUTHENTICATE = "AUTHENTICATE"
    READ_BALANCES = "READ_BALANCES"
    READ_POSITIONS = "READ_POSITIONS"
    READ_TRANSACTIONS = "READ_TRANSACTIONS"
    READ_ORDERS = "READ_ORDERS"
    LOOKUP_BY_CLIENT_ID = "LOOKUP_BY_CLIENT_ID"
    DEDUPLICATES_CLIENT_ID = "DEDUPLICATES_CLIENT_ID"
    SUBMIT_ORDER = "SUBMIT_ORDER"
    CANCEL_ORDER = "CANCEL_ORDER"


class CapabilityStatus(StrEnum):
    SUPPORTED_AUTHORIZED = "SUPPORTED_AUTHORIZED"  # technically available AND permitted
    SIMULATED = "SIMULATED"  # paper broker only
    MANUAL = "MANUAL"  # the user performs it; we record the result
    UNSUPPORTED = "UNSUPPORTED"
    BLOCKED_UNAUTHORIZED = "BLOCKED_UNAUTHORIZED"  # may exist technically, not permitted


class BrokerError(Exception):
    pass


class BrokerCapabilityError(BrokerError):
    pass


class BrokerTimeout(BrokerError):
    """The outcome of a request is unknown (it may or may not have been accepted)."""


class BrokerRejected(BrokerError):
    pass


@dataclass(frozen=True)
class BrokerOrderRequest:
    client_order_id: str
    account_ref: str
    instrument_id: str
    side: Side
    quantity: Decimal
    order_type: OrderType
    limit_price: Decimal | None
    currency: str


@dataclass(frozen=True)
class BrokerFill:
    broker_fill_id: str
    quantity: Decimal
    price: Decimal
    fees: Decimal
    filled_at: datetime


@dataclass(frozen=True)
class BrokerOrderStatus:
    broker_order_id: str
    client_order_id: str
    status: str  # OPEN, PARTIALLY_FILLED, FILLED, CANCELLED, REJECTED, EXPIRED
    filled_quantity: Decimal
    fills: tuple[BrokerFill, ...] = field(default_factory=tuple)
    reason: str = ""


@dataclass(frozen=True)
class BrokerPosition:
    instrument_id: str
    quantity: Decimal


class BrokerAdapter(Protocol):
    name: str

    def capabilities(self) -> dict[Capability, CapabilityStatus]: ...
    def get_cash(self, account_ref: str) -> dict[str, Decimal]: ...
    def get_positions(self, account_ref: str) -> list[BrokerPosition]: ...
    def submit_order(self, req: BrokerOrderRequest) -> BrokerOrderStatus: ...
    def cancel_order(self, broker_order_id: str) -> BrokerOrderStatus: ...
    def get_order(self, broker_order_id: str) -> BrokerOrderStatus: ...
    def find_by_client_id(self, client_order_id: str) -> BrokerOrderStatus | None: ...


def require(adapter: BrokerAdapter, cap: Capability, *, allow_simulated: bool = True) -> None:
    status = adapter.capabilities().get(cap, CapabilityStatus.UNSUPPORTED)
    ok = {CapabilityStatus.SUPPORTED_AUTHORIZED} | ({CapabilityStatus.SIMULATED} if allow_simulated else set())
    if status not in ok:
        raise BrokerCapabilityError(f"{adapter.name}: {cap.value} is {status.value}")
