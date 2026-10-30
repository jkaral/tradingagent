from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from pathlib import Path

from invest_agent.agents.team import (DataResearchAgent, Orchestrator, PortfolioManagerAgent, RiskComplianceAgent,
                                      RiskLimits, StrategyBuilderAgent, TaxManagerAgent)
from invest_agent.owner import load_owner_profile

ROOT = Path(__file__).resolve().parents[1]


def test_owner_profile_values():
    p = load_owner_profile(ROOT / "config" / "owner-profile.toml")
    assert p.province == "ON" and p.daily_loss_limit == D("100") and p.account_type == "NON_REGISTERED"
    assert p.provincial_marginal_rate == D("0.0505")


def test_daily_loss_limit_pauses_new_trading():
    """A day losing more than the limit pauses the risk agent for every later signal (needs your review)."""
    risk = RiskComplianceAgent(RiskLimits(daily_loss_limit=D("100")))
    from invest_agent.agents.team import InstrumentBrief, ResearchBrief, Signal
    from datetime import UTC, datetime
    brief = ResearchBrief(datetime(2026, 10, 1, tzinfo=UTC), {"A": InstrumentBrief(20, 0, 0.01, 300, 1)}, {}, [])
    d = risk.review_signals([Signal("s", "A", 1.0, "LIVE_PAPER")], brief, paused="DAILY_LOSS_LIMIT")
    assert d[0].outcome.value == "BLOCK" and "PAUSED:DAILY_LOSS_LIMIT" in d[0].reasons
    ok, notes = risk.check_orders([], equity=D("300"), spendable=D("300"), holdings={})
    assert not any("daily loss limit not set" in n for n in notes)


def test_smaller_of_dollar_and_percentage_limit_applies():
    p = load_owner_profile(ROOT / "config" / "owner-profile.toml")
    assert p.daily_loss_fraction == D("0.10")
    lim = RiskLimits(daily_loss_limit=p.daily_loss_limit, daily_loss_fraction=p.daily_loss_fraction)
    assert lim.effective_daily_loss_limit(D("100")) == D("10.00")   # 10% wins on a small account
    assert lim.effective_daily_loss_limit(D("5000")) == D("100")    # dollar cap wins once 10% exceeds it
    assert RiskLimits().effective_daily_loss_limit(D("100")) is None


def test_monthly_limits_loaded_and_goal_does_not_change_risk():
    p = load_owner_profile(ROOT / "config" / "owner-profile.toml")
    assert p.monthly_loss_fraction == D("0.10")
    import dataclasses
    fields = {f.name for f in dataclasses.fields(RiskLimits)}
    assert not any("success" in f or "goal" in f for f in fields)  # criteria are reporting only, never risk inputs


def test_profile_top_level_keys_not_swallowed_by_tables():
    import tomllib
    raw = tomllib.loads((ROOT / "config" / "owner-profile.toml").read_text())
    for k in ("province", "broker", "account_status", "llm_budget_max_fraction", "daily_loss_fraction"):
        assert k in raw, k
    assert load_owner_profile(ROOT / "config" / "owner-profile.toml").broker == "WEBULL_CA"
