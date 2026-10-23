"""Paper broker: in-process simulation with fault injection for tests.

Fills are produced explicitly by ``simulate_fill`` (driven by the test or the
paper scheduler), never implied by submission. Supports lookup and
de-duplication by client order id so recovery logic can be exercised; the
``supports_client_lookup`` switch turns that off to test the freeze path.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

from ..money import ZERO
from ..schemas import Side
from .base import (
    BrokerCapabilityError,
    BrokerFill,
    BrokerOrderRequest,
    BrokerOrderStatus,
    BrokerPosition,
    BrokerRejected,
    BrokerTimeout,
    Capability,
    CapabilityStatus,
)


@dataclass
class _Order:
    req: BrokerOrderRequest
    broker_order_id: str
    status: str = "OPEN"
    fills: list[BrokerFill] = field(default_factory=list)
    reason: str = ""

    @property
    def filled(self) -> Decimal:
        return sum((f.quantity for f in self.fills), ZERO)

    def view(self) -> BrokerOrderStatus:
        return BrokerOrderStatus(
            broker_order_id=self.broker_order_id, client_order_id=self.req.client_order_id,
            status=self.status, filled_quantity=self.filled, fills=tuple(self.fills), reason=self.reason,
        )


@dataclass
class FaultPlan:
    timeout_after_accept: int = 0  # next N submits: accept, then raise BrokerTimeout
    timeout_before_accept: int = 0  # next N submits: raise BrokerTimeout without accepting
    reject_next: int = 0
    fill_before_cancel: bool = False  # cancel race: a fill lands before the cancel is processed
    cancel_timeout: int = 0


class PaperBroker:
    name = "paper"

    def __init__(self, cash: dict[str, Decimal], positions: dict[str, Decimal] | None = None,
                 *, supports_client_lookup: bool = True):
        self.cash = dict(cash)
        self.positions = dict(positions or {})
        self.orders: dict[str, _Order] = {}
        self.by_client: dict[str, str] = {}
        self.faults = FaultPlan()
        self.supports_client_lookup = supports_client_lookup
        self._ids = itertools.count(1)
        self.submit_calls = 0

    def capabilities(self) -> dict[Capability, CapabilityStatus]:
        caps = {c: CapabilityStatus.SIMULATED for c in Capability}
        caps[Capability.AUTHENTICATE] = CapabilityStatus.UNSUPPORTED
        if not self.supports_client_lookup:
            caps[Capability.LOOKUP_BY_CLIENT_ID] = CapabilityStatus.UNSUPPORTED
            caps[Capability.DEDUPLICATES_CLIENT_ID] = CapabilityStatus.UNSUPPORTED
        return caps

    # -- reads --
    def get_cash(self, account_ref: str) -> dict[str, Decimal]:
        return dict(self.cash)

    def get_positions(self, account_ref: str) -> list[BrokerPosition]:
        return [BrokerPosition(k, v) for k, v in sorted(self.positions.items()) if v != ZERO]

    def get_order(self, broker_order_id: str) -> BrokerOrderStatus:
        return self.orders[broker_order_id].view()

    def find_by_client_id(self, client_order_id: str) -> BrokerOrderStatus | None:
        if not self.supports_client_lookup:
            raise BrokerCapabilityError("paper broker configured without client-id lookup")
        bid = self.by_client.get(client_order_id)
        return self.orders[bid].view() if bid else None

    # -- writes --
    def submit_order(self, req: BrokerOrderRequest) -> BrokerOrderStatus:
        self.submit_calls += 1
        if self.faults.timeout_before_accept:
            self.faults.timeout_before_accept -= 1
            raise BrokerTimeout("simulated timeout before acceptance")
        if self.faults.reject_next:
            self.faults.reject_next -= 1
            raise BrokerRejected("simulated rejection")
        if self.supports_client_lookup and req.client_order_id in self.by_client:
            # Broker-side de-duplication: return the existing order.
            return self.orders[self.by_client[req.client_order_id]].view()
        o = _Order(req=req, broker_order_id=f"P{next(self._ids):06d}")
        self.orders[o.broker_order_id] = o
        self.by_client[req.client_order_id] = o.broker_order_id
        if self.faults.timeout_after_accept:
            self.faults.timeout_after_accept -= 1
            raise BrokerTimeout("simulated timeout after acceptance")
        return o.view()

    def cancel_order(self, broker_order_id: str) -> BrokerOrderStatus:
        o = self.orders[broker_order_id]
        if self.faults.fill_before_cancel and o.status in ("OPEN", "PARTIALLY_FILLED"):
            self.faults.fill_before_cancel = False
            remaining = o.req.quantity - o.filled
            self.simulate_fill(broker_order_id, remaining, o.req.limit_price or Decimal("1"),
                               at=datetime.now(UTC))
        if self.faults.cancel_timeout:
            self.faults.cancel_timeout -= 1
            if o.status in ("OPEN", "PARTIALLY_FILLED"):
                o.status = "CANCELLED"
            raise BrokerTimeout("simulated cancel timeout")
        if o.status in ("OPEN", "PARTIALLY_FILLED"):
            o.status = "CANCELLED"
            o.reason = "cancelled by request"
        return o.view()

    # -- simulation driver --
    def simulate_fill(self, broker_order_id: str, quantity: Decimal, price: Decimal, *,
                      at: datetime, fees: Decimal = ZERO) -> BrokerOrderStatus:
        o = self.orders[broker_order_id]
        if o.status not in ("OPEN", "PARTIALLY_FILLED"):
            raise ValueError(f"cannot fill order in status {o.status}")
        remaining = o.req.quantity - o.filled
        if quantity <= ZERO or quantity > remaining:
            raise ValueError("fill quantity out of range")
        if o.req.limit_price is not None:
            if (o.req.side is Side.BUY and price > o.req.limit_price) or (
                o.req.side is Side.SELL and price < o.req.limit_price):
                raise ValueError("fill price violates limit")
        f = BrokerFill(broker_fill_id=f"{broker_order_id}-F{len(o.fills) + 1}", quantity=quantity,
                       price=price, fees=fees, filled_at=at)
        o.fills.append(f)
        ccy = o.req.currency
        signed = quantity if o.req.side is Side.BUY else -quantity
        self.positions[o.req.instrument_id] = self.positions.get(o.req.instrument_id, ZERO) + signed
        cash_delta = -(quantity * price) - fees if o.req.side is Side.BUY else quantity * price - fees
        self.cash[ccy] = self.cash.get(ccy, ZERO) + cash_delta
        o.status = "FILLED" if o.filled == o.req.quantity else "PARTIALLY_FILLED"
        return o.view()

    def expire(self, broker_order_id: str) -> BrokerOrderStatus:
        o = self.orders[broker_order_id]
        if o.status in ("OPEN", "PARTIALLY_FILLED"):
            o.status = "EXPIRED"
        return o.view()



# ---------------------------------------------------------------------------
# Persistence for CLI use (paper state survives between invocations)
# ---------------------------------------------------------------------------


def save_state(broker: PaperBroker, path) -> None:
    import json

    data = {
        "cash": {k: str(v) for k, v in broker.cash.items()},
        "positions": {k: str(v) for k, v in broker.positions.items()},
        "supports_client_lookup": broker.supports_client_lookup,
        "next_id": len(broker.orders) + 1,
        "orders": [
            {
                "broker_order_id": o.broker_order_id, "status": o.status, "reason": o.reason,
                "req": {"client_order_id": o.req.client_order_id, "account_ref": o.req.account_ref,
                        "instrument_id": o.req.instrument_id, "side": o.req.side.value,
                        "quantity": str(o.req.quantity), "order_type": str(o.req.order_type),
                        "limit_price": None if o.req.limit_price is None else str(o.req.limit_price),
                        "currency": o.req.currency},
                "fills": [{"broker_fill_id": f.broker_fill_id, "quantity": str(f.quantity), "price": str(f.price),
                           "fees": str(f.fees), "filled_at": f.filled_at.isoformat()} for f in o.fills],
            }
            for o in broker.orders.values()
        ],
    }
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    import os

    os.replace(tmp, path)  # atomic on POSIX


def load_state(path) -> PaperBroker:
    import json

    from ..money import to_decimal
    from ..schemas import OrderType

    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    b = PaperBroker({k: to_decimal(v) for k, v in data["cash"].items()},
                    {k: to_decimal(v) for k, v in data["positions"].items()},
                    supports_client_lookup=data["supports_client_lookup"])
    b._ids = itertools.count(data["next_id"])
    for od in data["orders"]:
        r = od["req"]
        req = BrokerOrderRequest(r["client_order_id"], r["account_ref"], r["instrument_id"], Side(r["side"]),
                                 to_decimal(r["quantity"]), OrderType(r["order_type"].split(".")[-1]),
                                 None if r["limit_price"] is None else to_decimal(r["limit_price"]), r["currency"])
        o = _Order(req=req, broker_order_id=od["broker_order_id"], status=od["status"], reason=od["reason"])
        o.fills = [BrokerFill(f["broker_fill_id"], to_decimal(f["quantity"]), to_decimal(f["price"]),
                              to_decimal(f["fees"]), datetime.fromisoformat(f["filled_at"])) for f in od["fills"]]
        b.orders[o.broker_order_id] = o
        b.by_client[req.client_order_id] = o.broker_order_id
    return b
