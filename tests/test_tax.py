from __future__ import annotations

from datetime import date
from decimal import Decimal as D

from invest_agent.tax import STATUS, TaxEvent, compute


def ev(txn, kind, d, qty="0", gross="0", fees="0", acct="nr1", atype="NON_REGISTERED", owner="SELF", ccy="CAD",
       fx=None, key="X", settle=None):
    return TaxEvent(txn, acct, atype, owner, date.fromisoformat(d), date.fromisoformat(settle) if settle else None,
                    kind, key, D(qty), D(gross), D(fees), ccy, D(fx) if fx else None)


def test_pooled_acb_not_fifo():
    r = compute([ev("1", "BUY", "2025-01-01", "10", "100"), ev("2", "BUY", "2025-02-01", "10", "300"),
                 ev("3", "SELL", "2025-06-01", "10", "250")], coverage_complete=True)
    d = r.dispositions[0]
    assert d.acb_cad == D("200.00")  # average cost 20/unit; FIFO would give 100
    assert d.gain_cad == D("50.00")
    assert r.complete and d.status == STATUS


def test_acb_pools_across_taxpayer_non_registered_accounts_only():
    r = compute([ev("1", "BUY", "2025-01-01", "10", "100", acct="nr1"),
                 ev("2", "BUY", "2025-01-02", "10", "300", acct="nr2"),
                 ev("3", "BUY", "2025-01-03", "10", "900", acct="tfsa", atype="TFSA"),
                 ev("4", "SELL", "2025-06-01", "5", "150", acct="nr1")], coverage_complete=True)
    assert r.dispositions[0].acb_cad == D("100.00")  # (100+300)/20 * 5; TFSA purchase excluded


def test_fees_and_fx_converted_to_cad():
    r = compute([ev("1", "BUY", "2025-01-01", "10", "100", "1", ccy="USD", fx="1.30"),
                 ev("2", "SELL", "2025-03-01", "10", "120", "1", ccy="USD", fx="1.40")], coverage_complete=True)
    d = r.dispositions[0]
    assert d.acb_cad == D("131.30") and d.proceeds_cad == D("168.00") and d.outlays_cad == D("1.40")


def test_missing_fx_marks_incomplete():
    r = compute([ev("1", "BUY", "2025-01-01", "10", "100", ccy="USD")], coverage_complete=True)
    assert not r.complete and any("MISSING_FX_RATE" in x for x in r.incomplete_reasons)


def test_return_of_capital_and_negative_acb():
    r = compute([ev("1", "BUY", "2025-01-01", "10", "100"), ev("2", "ROC", "2025-02-01", gross="60"),
                 ev("3", "ROC", "2025-03-01", gross="70")], coverage_complete=True)
    assert r.pools["X"].acb_cad == D("0")
    assert r.deemed_gains == [("X", date(2025, 3, 1), D("30"))]


def test_split_changes_quantity_not_acb():
    r = compute([ev("1", "BUY", "2025-01-01", "10", "100"), ev("2", "SPLIT", "2025-02-01", "10"),
                 ev("3", "SELL", "2025-03-01", "10", "60")], coverage_complete=True)
    assert r.dispositions[0].acb_cad == D("50.00")


def test_superficial_loss_detected_and_added_to_acb():
    r = compute([ev("1", "BUY", "2025-01-01", "10", "200"),
                 ev("2", "SELL", "2025-03-01", "10", "100"),
                 ev("3", "BUY", "2025-03-15", "10", "110")], coverage_complete=True)
    d = r.dispositions[0]
    assert "POTENTIAL_SUPERFICIAL_LOSS" in d.flags and d.superficial_denied_estimate_cad == D("100.00")
    assert r.pools["X"].acb_cad == D("210.00")  # 110 + denied 100


def test_no_superficial_loss_if_not_held_at_window_end():
    r = compute([ev("1", "BUY", "2025-01-01", "10", "200"), ev("2", "SELL", "2025-03-01", "10", "100"),
                 ev("3", "BUY", "2025-03-10", "10", "110"), ev("4", "SELL", "2025-03-20", "10", "120")],
                coverage_complete=True)
    assert "POTENTIAL_SUPERFICIAL_LOSS" not in r.dispositions[0].flags


def test_repurchase_in_registered_plan_flagged_not_added():
    r = compute([ev("1", "BUY", "2025-01-01", "10", "200"), ev("2", "SELL", "2025-03-01", "10", "100"),
                 ev("3", "BUY", "2025-03-05", "10", "100", acct="tfsa", atype="TFSA")], coverage_complete=True)
    d = r.dispositions[0]
    assert "POTENTIAL_SUPERFICIAL_LOSS" in d.flags
    assert any(f.startswith("SUBSTITUTE_ACQUIRED_IN_REGISTERED_PLAN") for f in d.flags)
    assert r.pools["X"].acb_cad == D("0")


def test_spouse_repurchase_flagged():
    r = compute([ev("1", "BUY", "2025-01-01", "10", "200"), ev("2", "SELL", "2025-03-01", "10", "100"),
                 ev("3", "BUY", "2025-02-20", "10", "100", acct="sp", owner="SPOUSE")], coverage_complete=True)
    assert "SUBSTITUTE_ACQUIRED_BY_AFFILIATED_PERSON" in r.dispositions[0].flags


def test_missing_cross_account_information_marks_incomplete():
    r = compute([ev("1", "BUY", "2025-01-01", "10", "200"), ev("2", "SELL", "2025-03-01", "10", "100")])
    assert not r.complete
    assert any("COVERAGE_UNCONFIRMED" in x for x in r.incomplete_reasons)
    assert any(f.startswith("INCOMPLETE") for f in r.dispositions[0].flags)


def test_oversell_is_flagged_not_guessed():
    r = compute([ev("1", "BUY", "2025-01-01", "5", "50"), ev("2", "SELL", "2025-03-01", "10", "100")],
                coverage_complete=True)
    assert not r.dispositions and any("OVERSELL" in x for x in r.incomplete_reasons)
