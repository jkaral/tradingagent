from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from invest_agent.hashing import content_hash
from invest_agent.money import MoneyError, is_multiple_of, round_down_to_increment, round_money, to_decimal
from invest_agent.schemas import InvestmentPolicy, MarketObservation

decimals = st.decimals(min_value=D("0"), max_value=D("1000000"), allow_nan=False, allow_infinity=False, places=6)
increments = st.sampled_from([D("1"), D("0.01"), D("0.000001"), D("0.5"), D("5")])


@given(decimals, increments)
def test_round_down_never_exceeds_and_is_multiple(v, inc):
    r = round_down_to_increment(v, inc)
    assert r <= v
    assert v - r < inc
    assert is_multiple_of(r, inc)


def test_floats_rejected_everywhere():
    with pytest.raises(MoneyError):
        to_decimal(0.1)
    with pytest.raises(ValidationError):
        MarketObservation(instrument_id="X", observed_at=datetime.now(UTC), available_at=datetime.now(UTC),
                          ingested_at=datetime.now(UTC), provider="p", dataset_version="v", currency="CAD", close=1.5)


def test_bankers_rounding_for_reporting():
    assert round_money(D("2.675"), "CAD") == D("2.68")
    assert round_money(D("2.665"), "CAD") == D("2.66")


def test_canonical_hash_ignores_decimal_representation():
    assert content_hash({"q": D("10")}) == content_hash({"q": D("10.000")})
    assert content_hash({"q": D("10")}) != content_hash({"q": D("10.01")})


def test_available_before_observed_rejected():
    t = datetime(2026, 1, 2, tzinfo=UTC)
    with pytest.raises(ValidationError):
        MarketObservation(instrument_id="X", observed_at=t, available_at=t.replace(day=1), ingested_at=t,
                          provider="p", dataset_version="v", currency="CAD", close="1")


def test_naive_timestamps_rejected():
    with pytest.raises(ValidationError):
        MarketObservation(instrument_id="X", observed_at=datetime(2026, 1, 2), available_at=datetime(2026, 1, 2),
                          ingested_at=datetime(2026, 1, 2), provider="p", dataset_version="v", currency="CAD", close="1")


def test_policy_weights_must_sum_to_one(cfg):
    raw = cfg.policy.model_dump()
    raw["cash_target"] = D("0.10")
    with pytest.raises(ValidationError):
        InvestmentPolicy.model_validate(raw)


def test_unset_limits_block_live_activation(cfg):
    p = cfg.policy.model_copy(update={"max_order_notional": None, "rolling_limits": ()})
    missing = p.missing_for_live()
    assert "max_order_notional" in missing and "rolling_limits" in missing and "hypothetical_policy" in missing


def test_policy_hash_changes_with_material_content(cfg):
    p2 = cfg.policy.model_copy(update={"cash_reserve_min": D("501")})
    assert p2.content_hash != cfg.policy.content_hash
