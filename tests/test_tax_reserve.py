from __future__ import annotations

from decimal import Decimal as D

import pytest

from invest_agent.ledger import internal_book
from invest_agent.tax_reserve import TaxProfile, current_reserve, estimate, federal_tax, record_monthly, release


def prof(**kw):
    base = dict(year=2026, province="ON", other_income_estimate=D("0"), provincial_marginal_rate=D("0.0505"))
    base.update(kw)
    return TaxProfile(**base)


def test_federal_tax_hand_checked():
    assert federal_tax(D("16452")) == D("0")
    assert federal_tax(D("50000")) == D("4696.72")  # 50000*14% - 16452*14%
    # 10k of extra income straddling the first bracket edge at 60k->70k is taxed at 20.5%
    assert federal_tax(D("70000")) - federal_tax(D("60000")) == D("2050.000")


def test_low_income_owes_no_federal_tax_but_floor_still_reserves():
    e = estimate(prof(other_income_estimate=D("5000"), floor_rate=D("0.25")), D("400"))
    assert e.federal == D("0.00")
    assert e.provincial == D("20.20")  # 400 * 5.05% (conservative: ignores provincial credits)
    assert e.reserve_target == D("100.00")  # 25% buffer you chose
    assert any(n.startswith("BELOW_BASIC_PERSONAL_AMOUNT") for n in e.notes)


def test_capital_vs_business_treatment():
    b = estimate(prof(other_income_estimate=D("60000")), D("10000"))
    c = estimate(prof(other_income_estimate=D("60000"), treatment="CAPITAL"), D("10000"))
    assert b.taxable_trading_income == D("10000") and c.taxable_trading_income == D("5000")
    assert b.federal == D("2050.00") and c.federal < b.federal


def test_losses_reserve_nothing_and_are_explained():
    e = estimate(prof(), D("-300"))
    assert e.reserve_target == D("0.00")
    assert any("NET_BUSINESS_LOSS" in n for n in e.notes)


def test_instalment_warning_threshold_quebec_lower():
    big = estimate(prof(other_income_estimate=D("60000")), D("15000"))
    assert big.instalment_warning and "instalments" in big.instalment_warning
    qc = estimate(prof(province="QC", other_income_estimate=D("60000")), D("8000"))
    assert qc.instalment_threshold == D("1800") and qc.instalment_warning


def test_unencoded_year_refused():
    with pytest.raises(ValueError):
        TaxProfile(year=2027, province="ON", other_income_estimate=D("0"), provincial_marginal_rate=D("0.05"))


def test_reserve_is_ratcheted_and_blocks_spending(world):
    acct = world.cfg.account.account_id
    before = internal_book(world.conn, acct).available_cash("CAD")
    _, change = record_monthly(world.conn, acct, prof(floor_rate=D("0.25")), D("800"), "2026-10", world.clock(), "t")
    assert change == D("200.00") and current_reserve(world.conn, acct) == D("200.00")
    assert internal_book(world.conn, acct).available_cash("CAD") == before - D("200.00")
    # a losing month does not silently release the reserve
    est, change = record_monthly(world.conn, acct, prof(floor_rate=D("0.25")), D("100"), "2026-11", world.clock(), "t")
    assert change == D("0") and any("RESERVE_KEPT" in n for n in est.notes)
    with pytest.raises(ValueError):
        release(world.conn, acct, D("50"), "", "t", world.clock())
    assert release(world.conn, acct, D("50"), "tax paid with 2026 return", "t", world.clock()) == D("150.00")
    n = world.conn.execute("SELECT COUNT(*) FROM audit_events WHERE event_type LIKE 'TAX_RESERVE_%'").fetchone()[0]
    assert n == 3
