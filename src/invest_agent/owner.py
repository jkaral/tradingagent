"""Owner profile (config/owner-profile.toml): province, tax assumptions, risk limits."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .config import load_toml
from .money import to_decimal


@dataclass(frozen=True)
class OwnerProfile:
    province: str
    provincial_marginal_rate: Decimal
    other_income_estimate: Decimal
    tax_treatment: str
    tax_floor_rate: Decimal
    account_type: str
    daily_loss_limit: Decimal | None
    daily_loss_fraction: Decimal | None
    monthly_loss_fraction: Decimal | None
    monthly_profit_goal: Decimal | None
    broker: str
    broker_permission_status: str


def load_owner_profile(path: str | Path) -> OwnerProfile:
    r = load_toml(path)
    dll = r.get("daily_loss_limit")
    prof = OwnerProfile(
        province=r["province"], provincial_marginal_rate=to_decimal(r["provincial_marginal_rate"]),
        other_income_estimate=to_decimal(r.get("other_income_estimate", "0")),
        tax_treatment=r.get("tax_treatment", "BUSINESS"), tax_floor_rate=to_decimal(r.get("tax_floor_rate", "0.25")),
        account_type=r.get("account_type", "NON_REGISTERED"),
        daily_loss_limit=to_decimal(dll) if dll not in (None, "") else None,
        daily_loss_fraction=to_decimal(r["daily_loss_fraction"]) if r.get("daily_loss_fraction") else None,
        monthly_loss_fraction=to_decimal(r["monthly_loss_fraction"]) if r.get("monthly_loss_fraction") else None,
        monthly_profit_goal=to_decimal(r["monthly_profit_goal"]) if r.get("monthly_profit_goal") else None,
        broker=r.get("broker", "UNKNOWN"), broker_permission_status=r.get("broker_permission_status", "PENDING"))
    if prof.daily_loss_limit is not None and prof.daily_loss_limit <= 0:
        raise ValueError("daily_loss_limit must be positive")
    if prof.daily_loss_fraction is not None and not 0 < prof.daily_loss_fraction < 1:
        raise ValueError("daily_loss_fraction must be between 0 and 1, e.g. 0.10")
    return prof
