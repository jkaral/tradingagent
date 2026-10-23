"""Tax *records* support for non-registered accounts - estimates for professional review.

What this does
* Converts each transaction to CAD using the rate supplied with the record
  (missing rate -> calculation marked INCOMPLETE).
* Pools adjusted cost base (ACB) of identical properties across ALL of the
  taxpayer's non-registered accounts (ITA s.47(1) averaging), not FIFO and
  not per-account.
* Applies return of capital (reduces ACB; a negative ACB is flagged as a
  deemed gain, cf. s.40(3)), reinvested/non-cash distributions (increase ACB)
  and splits (quantity change, ACB unchanged).
* Flags POTENTIAL superficial losses (s.54): a loss where the taxpayer or an
  affiliated person acquires identical property in the window from 30 days
  before to 30 days after the disposition, and holds it at the end of that
  window. The denied portion uses the commonly applied proportion
  min(sold, acquired_in_window, held_at_end) / sold; confirm with a professional.

What this does NOT do
* It does not decide whether gains are on capital or income account.
* It does not file returns, make elections (e.g. s.39(4)) or assert final
  treatment. Every output is labelled ESTIMATE_FOR_PROFESSIONAL_REVIEW.
* It cannot see accounts or affiliated persons (e.g. a spouse) that were not
  supplied; unless ``coverage_complete`` is asserted, superficial-loss
  results are marked INCOMPLETE.

Registered accounts (TFSA, FHSA, RRSP, RRIF) are excluded from ACB pools but
their acquisitions are considered for superficial-loss detection; a loss
denied because the substitute was bought in a registered plan generally does
not get added to any ACB you can use - flagged for review.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .money import ZERO, round_money

STATUS = "ESTIMATE_FOR_PROFESSIONAL_REVIEW"
REGISTERED = {"TFSA", "FHSA", "RRSP", "RRIF"}


@dataclass(frozen=True)
class TaxEvent:
    txn_id: str
    account_id: str
    account_type: str  # TFSA/FHSA/RRSP/RRIF/NON_REGISTERED
    owner: str  # "SELF" or an affiliated person label, e.g. "SPOUSE"
    trade_date: date
    settlement_date: date | None
    kind: str  # BUY, SELL, ROC, NCDIS, SPLIT, DIVIDEND
    acb_key: str  # identical-property key
    quantity: Decimal  # units bought/sold; for SPLIT the additional units received
    gross_amount: Decimal  # instrument currency; for ROC/NCDIS the amount
    fees: Decimal
    currency: str
    fx_rate_to_cad: Decimal | None

    @property
    def effective_date(self) -> date:
        # Convention used for acquisition/disposition timing in the superficial-loss
        # window: settlement date when known, else trade date. Confirm for your facts.
        return self.settlement_date or self.trade_date


@dataclass
class Disposition:
    txn_id: str
    acb_key: str
    date: date
    quantity: Decimal
    proceeds_cad: Decimal
    acb_cad: Decimal
    outlays_cad: Decimal
    gain_cad: Decimal
    flags: list[str] = field(default_factory=list)
    superficial_denied_estimate_cad: Decimal = ZERO
    status: str = STATUS


@dataclass
class Pool:
    quantity: Decimal = ZERO
    acb_cad: Decimal = ZERO

    @property
    def per_unit(self) -> Decimal | None:
        return self.acb_cad / self.quantity if self.quantity else None


@dataclass
class TaxReport:
    pools: dict[str, Pool]
    dispositions: list[Disposition]
    deemed_gains: list[tuple[str, date, Decimal]]
    income_items: list[tuple[str, date, str, Decimal]]
    incomplete_reasons: list[str]
    status: str = STATUS
    _sl_adjustments: list = field(default_factory=list, repr=False)

    @property
    def complete(self) -> bool:
        return not self.incomplete_reasons


_ORDER = {"SL_ADJ": -1, "SPLIT": 0, "ROC": 1, "NCDIS": 2, "DIVIDEND": 3, "BUY": 4, "SELL": 5}


def _cad(e: TaxEvent, amount: Decimal, problems: list[str]) -> Decimal | None:
    if e.currency == "CAD":
        return amount
    if e.fx_rate_to_cad is None:
        problems.append(f"MISSING_FX_RATE:{e.txn_id}")
        return None
    return amount * e.fx_rate_to_cad


def compute(events: list[TaxEvent], *, coverage_complete: bool = False, max_passes: int = 6) -> TaxReport:
    """Iterates because a denied superficial loss is added to the pooled ACB of
    the substituted property (s.53(1)(f)) when the substitute is held in the
    taxpayer's own non-registered account, which can change later dispositions."""
    adjustments: tuple = ()
    for _ in range(max_passes):
        rep = _compute_once(events, coverage_complete, adjustments)
        new = tuple(sorted(rep._sl_adjustments))
        if new == adjustments:
            return rep
        adjustments = new
    rep.incomplete_reasons.append("SUPERFICIAL_LOSS_ADJUSTMENTS_DID_NOT_CONVERGE: review manually")
    return rep


def _compute_once(events: list[TaxEvent], coverage_complete: bool, adjustments: tuple) -> TaxReport:
    problems: list[str] = []
    if not coverage_complete:
        problems.append(
            "COVERAGE_UNCONFIRMED: transactions in other accounts (incl. registered plans) and by affiliated "
            "persons such as a spouse may affect ACB and superficial losses; not all are known to this tool."
        )
    pools: dict[str, Pool] = defaultdict(Pool)
    dispositions: list[Disposition] = []
    deemed: list[tuple[str, date, Decimal]] = []
    income: list[tuple[str, date, str, Decimal]] = []
    taxable = [e for e in events if e.owner == "SELF" and e.account_type == "NON_REGISTERED"]
    adj_events = [TaxEvent(f"SLADJ-{src}", "-", "NON_REGISTERED", "SELF", d, None, "SL_ADJ", key, ZERO, amt,
                           ZERO, "CAD", None) for key, d, amt, src in adjustments]
    for e in sorted(taxable + adj_events, key=lambda x: (x.trade_date, _ORDER.get(x.kind, 9), x.txn_id)):
        pool = pools[e.acb_key]
        if e.kind == "SL_ADJ":
            pool.acb_cad += e.gross_amount
        elif e.kind == "BUY":
            cost = _cad(e, e.gross_amount + e.fees, problems)
            if cost is None:
                continue
            pool.quantity += e.quantity
            pool.acb_cad += cost
        elif e.kind == "SELL":
            if e.quantity > pool.quantity:
                problems.append(f"OVERSELL:{e.txn_id}: sold {e.quantity} but pool holds {pool.quantity} "
                                "(missing purchase history or transfers)")
                continue
            proceeds = _cad(e, e.gross_amount, problems)
            outlays = _cad(e, e.fees, problems)
            if proceeds is None or outlays is None:
                continue
            acb = pool.acb_cad * e.quantity / pool.quantity
            pool.acb_cad -= acb
            pool.quantity -= e.quantity
            dispositions.append(Disposition(e.txn_id, e.acb_key, e.effective_date, e.quantity, proceeds, acb,
                                            outlays, proceeds - acb - outlays))
        elif e.kind == "ROC":
            amt = _cad(e, e.gross_amount, problems)
            if amt is None:
                continue
            pool.acb_cad -= amt
            if pool.acb_cad < ZERO:
                deemed.append((e.acb_key, e.trade_date, -pool.acb_cad))
                pool.acb_cad = ZERO
        elif e.kind == "NCDIS":
            amt = _cad(e, e.gross_amount, problems)
            if amt is not None:
                pool.acb_cad += amt
        elif e.kind == "SPLIT":
            pool.quantity += e.quantity
        elif e.kind == "DIVIDEND":
            amt = _cad(e, e.gross_amount, problems)
            if amt is not None:
                income.append((e.acb_key, e.trade_date, "DIVIDEND (type/eligibility per issuer slips)", amt))
        else:
            problems.append(f"UNSUPPORTED_EVENT:{e.txn_id}:{e.kind}")
    sl_adj = _flag_superficial(events, dispositions, coverage_complete)
    for d in dispositions:
        d.proceeds_cad = round_money(d.proceeds_cad, "CAD")
        d.acb_cad = round_money(d.acb_cad, "CAD")
        d.outlays_cad = round_money(d.outlays_cad, "CAD")
        d.gain_cad = round_money(d.gain_cad, "CAD")
    rep = TaxReport(dict(pools), dispositions, deemed, income, problems)
    rep._sl_adjustments = sl_adj
    return rep


def _holdings_on(events: list[TaxEvent], key: str, on: date) -> Decimal:
    """Units of ``key`` held by the taxpayer and known affiliated persons at end of ``on``."""
    q = ZERO
    for e in events:
        if e.acb_key != key or e.effective_date > on:
            continue
        if e.kind in ("BUY", "SPLIT"):
            q += e.quantity
        elif e.kind == "SELL":
            q -= e.quantity
    return q


def _flag_superficial(events: list[TaxEvent], dispositions: list[Disposition], coverage_complete: bool) -> list:
    """Returns ACB adjustments (key, date, amount, source_txn) for substitutes held in
    the taxpayer's own non-registered accounts."""
    adjustments = []
    for d in dispositions:
        if d.gain_cad >= ZERO:
            continue
        start, end = d.date - timedelta(days=30), d.date + timedelta(days=30)
        acquired = [e for e in events if e.acb_key == d.acb_key and e.kind == "BUY"
                    and start <= e.effective_date <= end and e.txn_id != d.txn_id]
        bought = sum((e.quantity for e in acquired), ZERO)
        held_end = _holdings_on(events, d.acb_key, end)
        if bought > ZERO and held_end > ZERO:
            share = min(d.quantity, bought, held_end) / d.quantity
            d.superficial_denied_estimate_cad = round_money(-d.gain_cad * share, "CAD")
            d.flags.append("POTENTIAL_SUPERFICIAL_LOSS")
            if any(e.account_type in REGISTERED for e in acquired):
                d.flags.append("SUBSTITUTE_ACQUIRED_IN_REGISTERED_PLAN: denied loss may not be recoverable via ACB")
            if any(e.owner != "SELF" for e in acquired):
                d.flags.append("SUBSTITUTE_ACQUIRED_BY_AFFILIATED_PERSON")
            own = [e for e in acquired if e.owner == "SELF" and e.account_type == "NON_REGISTERED"]
            own_share = sum((e.quantity for e in own), ZERO) / bought
            if own:
                amt = round_money(d.superficial_denied_estimate_cad * own_share, "CAD")
                when = max([d.date] + [e.trade_date for e in own])
                adjustments.append((d.acb_key, when, amt, d.txn_id))
                d.flags.append(f"DENIED_LOSS_ADDED_TO_POOLED_ACB_ESTIMATE:{amt}")
        if not coverage_complete:
            d.flags.append("INCOMPLETE: other accounts/affiliated persons not confirmed")
    return adjustments
