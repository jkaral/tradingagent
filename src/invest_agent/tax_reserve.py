"""Monthly tax set-aside ("tax reserve") for a non-registered trading account.

Each month this estimates the tax attributable to the year's net realized
trading profit and earmarks that much cash so the trading strategy cannot
spend it. It never moves money: moving the reserve to a separate bank account
is a manual step you take (no automatic transfers).

Method (estimate for planning, not a tax calculation)
* Federal: 2026 brackets and basic personal amount, as published for 2026
  (secondary sources citing CRA; verify on canada.ca). Incremental tax =
  tax(other_income + taxable_trading) - tax(other_income). Credits other than
  the basic personal amount are ignored, which overstates tax (conservative).
* Provincial: a flat marginal rate YOU supply (your province, ideally from your
  accountant). Provincial basic credits are ignored (conservative).
* Treatment: BUSINESS (default; 100% of net profit taxable) or CAPITAL (50%
  inclusion; net capital losses are not deducted from other income).
* Optional self-employed CPP on business income - whether it applies to
  trading income is UNCONFIRMED; off by default, ask your accountant.
* Reserve target = max(estimated tax, floor_rate x taxable trading income).
  The floor is your own conservative buffer, not a tax rate.

Instalments: CRA may require quarterly instalments (due Mar 15, Jun 15, Sep 15,
Dec 15) if net tax owing exceeds $3,000 ($1,800 in Quebec) in the current year
and in either of the two previous years. This module flags when the estimate
crosses the threshold; it does not file or pay anything.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal

from . import audit
from .db import get_state, set_state, transaction
from .money import ZERO, round_money, to_decimal

STATUS = "ESTIMATE_FOR_PLANNING_NOT_TAX_ADVICE"

# 2026 federal brackets: (upper bound of bracket, rate). Source: CRA 2026 indexation as
# reported by Wealthsimple/TaxTips (2.0% indexation; lowest rate 14% from July 2025).
FEDERAL_2026 = [
    (Decimal("58523"), Decimal("0.14")),
    (Decimal("117045"), Decimal("0.205")),
    (Decimal("181440"), Decimal("0.26")),
    (Decimal("258482"), Decimal("0.29")),
    (None, Decimal("0.33")),
]
BPA_MAX_2026 = Decimal("16452")
BPA_MIN_2026 = Decimal("14829")
BPA_PHASEOUT = (Decimal("181440"), Decimal("258482"))
LOWEST_RATE = Decimal("0.14")
CPP_EXEMPTION = Decimal("3500")
INSTALMENT_DUE = ("03-15", "06-15", "09-15", "12-15")


@dataclass(frozen=True)
class TaxProfile:
    year: int
    province: str | None  # two-letter code; None = unknown
    other_income_estimate: Decimal  # employment etc. for the year, CAD
    provincial_marginal_rate: Decimal  # user/accountant supplied assumption
    treatment: Literal["BUSINESS", "CAPITAL"] = "BUSINESS"
    include_cpp: bool = False
    cpp_self_employed_rate: Decimal = Decimal("0.119")  # unverified for trading income
    floor_rate: Decimal = Decimal("0")

    def __post_init__(self):
        if self.year != 2026:
            raise ValueError("only 2026 federal parameters are encoded; add the year's verified parameters first")
        if not ZERO <= self.provincial_marginal_rate < Decimal("0.3"):
            raise ValueError("provincial_marginal_rate looks wrong; expected a fraction such as 0.0505")
        if not ZERO <= self.floor_rate < 1:
            raise ValueError("floor_rate must be a fraction")


def _bpa(income: Decimal) -> Decimal:
    lo, hi = BPA_PHASEOUT
    if income <= lo:
        return BPA_MAX_2026
    if income >= hi:
        return BPA_MIN_2026
    return BPA_MAX_2026 - (BPA_MAX_2026 - BPA_MIN_2026) * (income - lo) / (hi - lo)


def federal_tax(taxable_income: Decimal) -> Decimal:
    """Basic federal tax after the basic personal amount credit (other credits ignored)."""
    if taxable_income <= ZERO:
        return ZERO
    tax, prev = ZERO, ZERO
    for upper, rate in FEDERAL_2026:
        top = taxable_income if upper is None else min(taxable_income, upper)
        if top > prev:
            tax += (top - prev) * rate
        if upper is None or taxable_income <= upper:
            break
        prev = upper
    return max(tax - _bpa(taxable_income) * LOWEST_RATE, ZERO)


@dataclass
class ReserveEstimate:
    year: int
    treatment: str
    ytd_net_realized: Decimal
    taxable_trading_income: Decimal
    federal: Decimal
    provincial: Decimal
    cpp: Decimal
    estimated_tax: Decimal
    reserve_target: Decimal
    instalment_threshold: Decimal
    instalment_warning: str | None
    notes: list[str]
    status: str = STATUS


def estimate(profile: TaxProfile, ytd_net_realized: Decimal) -> ReserveEstimate:
    notes: list[str] = []
    if profile.province is None:
        notes.append("PROVINCE_UNKNOWN: provincial rate is your assumption only")
    if profile.treatment == "BUSINESS":
        taxable = max(ytd_net_realized, ZERO)
        if ytd_net_realized < ZERO:
            notes.append("NET_BUSINESS_LOSS: may be deductible against other income; confirm with an accountant")
    else:
        taxable = max(ytd_net_realized, ZERO) / 2
        if ytd_net_realized < ZERO:
            notes.append("NET_CAPITAL_LOSS: deductible only against capital gains (carry back 3 / forward)")
    other = profile.other_income_estimate
    fed = federal_tax(other + taxable) - federal_tax(other)
    prov = taxable * profile.provincial_marginal_rate
    cpp = ZERO
    if profile.include_cpp and profile.treatment == "BUSINESS":
        cpp = max(taxable - CPP_EXEMPTION, ZERO) * profile.cpp_self_employed_rate
        notes.append("CPP_INCLUDED: applicability to trading income unconfirmed")
    total = fed + prov + cpp
    target = max(total, taxable * profile.floor_rate)
    if target > total:
        notes.append(f"FLOOR_APPLIED: reserving {profile.floor_rate} of taxable trading income (your buffer)")
    threshold = Decimal("1800") if profile.province == "QC" else Decimal("3000")
    warn = None
    if total > threshold:
        warn = (f"Estimated tax on trading alone ({round_money(total, 'CAD')}) exceeds {threshold}: CRA may require "
                f"quarterly instalments next year (due {', '.join(INSTALMENT_DUE)}) if this also happened in either "
                "of the two prior years. Check your CRA instalment reminders.")
    if federal_tax(other) == ZERO and fed == ZERO:
        notes.append("BELOW_BASIC_PERSONAL_AMOUNT: no federal tax estimated at this income level; still report it")
    return ReserveEstimate(profile.year, profile.treatment, ytd_net_realized, taxable, round_money(fed, "CAD"),
                           round_money(prov, "CAD"), round_money(cpp, "CAD"), round_money(total, "CAD"),
                           round_money(target, "CAD"), threshold, warn, notes)


def _key(account_id: str) -> str:
    return f"tax_reserve:{account_id}"


def current_reserve(conn: sqlite3.Connection, account_id: str) -> Decimal:
    raw = get_state(conn, _key(account_id))
    return to_decimal(json.loads(raw)["amount"]) if raw else ZERO


def record_monthly(conn: sqlite3.Connection, account_id: str, profile: TaxProfile, ytd_net_realized: Decimal,
                   month: str, now: datetime, actor: str) -> tuple[ReserveEstimate, Decimal]:
    """Set the earmarked reserve to this month's target. Returns (estimate, change).

    The reserve only increases within a year; a lower estimate (e.g. after a losing
    month) keeps the higher reserve until you release it deliberately at year end.
    """
    est = estimate(profile, ytd_net_realized)
    with transaction(conn):
        prev = current_reserve(conn, account_id)
        new = max(prev, est.reserve_target)
        if est.reserve_target < prev:
            est.notes.append(f"RESERVE_KEPT: estimate fell to {est.reserve_target}; keeping {prev} until year-end review")
        set_state(conn, _key(account_id), json.dumps({"amount": str(new), "month": month, "year": profile.year}),
                  actor, now)
        audit.record(conn, actor=actor, event_type="TAX_RESERVE_UPDATED", now=now, input_refs=(account_id, month),
                     reasons=tuple(est.notes), payload={k: str(v) for k, v in asdict(est).items()})
    return est, new - prev


def release(conn: sqlite3.Connection, account_id: str, amount: Decimal, note: str, actor: str, now: datetime) -> Decimal:
    """Deliberate human release (e.g. after the return is filed and tax paid)."""
    if not note.strip():
        raise ValueError("a note is required to release a tax reserve")
    with transaction(conn):
        prev = current_reserve(conn, account_id)
        new = max(prev - amount, ZERO)
        set_state(conn, _key(account_id), json.dumps({"amount": str(new), "released": str(amount)}), actor, now)
        audit.record(conn, actor=actor, event_type="TAX_RESERVE_RELEASED", now=now, input_refs=(account_id,),
                     reasons=(note,), payload={"from": str(prev), "to": str(new)})
    return new
