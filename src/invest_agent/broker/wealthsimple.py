"""INTEGRATION STUB - Wealthsimple.

No authorised programmatic access for third-party software has been
established (see docs/broker_feasibility.md, checked 2026-10-23). Wealthsimple's
help centre states the platform is intended for investing "without the use of
electronic aids (such as APIs, algorithms, and more)", and its Terms prohibit
scraping and reverse engineering.

Therefore every method raises ``BrokerCapabilityError``. This module must not
be extended with unofficial endpoints, login automation, cookie extraction or
MFA workarounds. Account data enters the system only through user-provided
exports (see ``importers.py``); orders are entered manually by the user.
"""

from __future__ import annotations

from decimal import Decimal

from .base import (
    BrokerCapabilityError,
    BrokerOrderRequest,
    BrokerOrderStatus,
    BrokerPosition,
    Capability,
    CapabilityStatus,
)

EVIDENCE_REF = "docs/broker_feasibility.md#summary (2026-10-23)"


class WealthsimpleStub:
    name = "wealthsimple-stub"
    is_stub = True

    def capabilities(self) -> dict[Capability, CapabilityStatus]:
        caps = {c: CapabilityStatus.BLOCKED_UNAUTHORIZED for c in Capability}
        # Data can be obtained by the user exporting statements/reports manually.
        caps[Capability.READ_POSITIONS] = CapabilityStatus.MANUAL
        caps[Capability.READ_BALANCES] = CapabilityStatus.MANUAL
        caps[Capability.READ_TRANSACTIONS] = CapabilityStatus.MANUAL
        return caps

    def _blocked(self, what: str):
        raise BrokerCapabilityError(
            f"Wealthsimple {what}: no authorised third-party access is established "
            f"({EVIDENCE_REF}). Use a user-provided export or manual entry."
        )

    def get_cash(self, account_ref: str) -> dict[str, Decimal]:
        self._blocked("read balances")

    def get_positions(self, account_ref: str) -> list[BrokerPosition]:
        self._blocked("read positions")

    def submit_order(self, req: BrokerOrderRequest) -> BrokerOrderStatus:
        self._blocked("submit order")

    def cancel_order(self, broker_order_id: str) -> BrokerOrderStatus:
        self._blocked("cancel order")

    def get_order(self, broker_order_id: str) -> BrokerOrderStatus:
        self._blocked("read orders")

    def find_by_client_id(self, client_order_id: str) -> BrokerOrderStatus | None:
        self._blocked("look up order")
