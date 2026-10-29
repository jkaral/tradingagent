"""Build and run the five-agent paper simulation on SYNTHETIC data, and render a report."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from ..costs import CostModel
from ..marketdata import PriceBook
from ..money import round_money
from ..schemas import AccountType
from ..synthetic import generate, trading_days
from ..tax_reserve import TaxProfile
from .edge import EdgeConfig, Verdict
from .signals import planted_trend_series, synthetic_calendar
from .team import (DataResearchAgent, Orchestrator, PortfolioManagerAgent, RiskComplianceAgent, RiskLimits,
                   SimResult, StrategyBuilderAgent, TaxManagerAgent)

CA_IDS = ["HYP-CA-EQ", "HYP-INTL-EQ", "HYP-CA-BOND"]  # CAD synthetic instruments


def build_and_run(*, start: date, end: date, trade_from: date, capital: Decimal, planted_edge: bool = False,
                  seed: int = 7, account_type: AccountType = AccountType.NON_REGISTERED,
                  other_income: Decimal = Decimal("5000"), provincial_rate: Decimal = Decimal("0.0505"),
                  readers=()) -> SimResult:
    specs = {k: v for k, v in __import__("invest_agent.synthetic", fromlist=["DEFAULT_SPECS"]).DEFAULT_SPECS.items()
             if k in CA_IDS}
    obs, fx = generate(start, end, seed=seed, specs=specs)
    ids = list(CA_IDS)
    if planted_edge:
        obs += planted_trend_series("HYP-TREND", start, end, seed=seed + 1)
        ids.append("HYP-TREND")
    prices = PriceBook(obs, fx)
    cal = synthetic_calendar(start, end, ids)
    costs = CostModel(fx_cost_bps=Decimal("0"))
    limits = RiskLimits(account_type=account_type)
    orch = Orchestrator(
        DataResearchAgent(prices, cal, ids, readers=readers),
        StrategyBuilderAgent(prices, cal, ids, costs, edge_cfg=EdgeConfig()),
        RiskComplianceAgent(limits),
        PortfolioManagerAgent(limits.max_position_fraction),
        TaxManagerAgent(TaxProfile(year=2026, province=None, other_income_estimate=other_income,
                                   provincial_marginal_rate=provincial_rate, floor_rate=Decimal("0.25"))),
        prices, costs, capital)
    days = [d for d in trading_days(trade_from, end)]
    return orch.run(days)


def report_md(r: SimResult, *, title: str) -> str:
    pnl = r.end_equity - r.start_cash
    lines = [f"# {title}", "",
             "> SYNTHETIC DATA, PAPER ONLY. Demonstrates how the agents interact and how the profit detector "
             "behaves; it is not evidence that any strategy will make money.", "",
             f"- Start cash: {r.start_cash} CAD; end equity: {round_money(r.end_equity, 'CAD')} CAD "
             f"(change {round_money(pnl, 'CAD')})",
             f"- Paper trades: {r.trades}; realized P&L: {round_money(r.realized, 'CAD')} CAD; "
             f"tax reserve held: {round_money(r.tax_reserve, 'CAD')} CAD",
             f"- Risk blocks by reason: {r.blocked or 'none'}", "",
             "## Profit detector verdicts (latest monthly re-test)", "",
             "| Strategy:instrument | Verdict | Days | Trades | Net ann. | B&H ann. | p adj. | p random | Why |",
             "|---|---|---:|---:|---:|---:|---:|---:|---|"]
    for e in sorted(r.edge_reports, key=lambda x: (x.verdict != Verdict.CANDIDATE_EDGE, x.strategy)):
        lines.append(f"| {e.strategy} | **{e.verdict.value}** | {e.days} | {e.trades} | {e.annualised_net:+.1%} | "
                     f"{e.buy_and_hold_annualised:+.1%} | {e.p_adjusted:.3f} | {e.p_random_control:.3f} | "
                     f"{'; '.join(e.reasons)} |")
    lines += ["", "## Tax manager (monthly set-aside)", "", "| Month | YTD realized | Est. tax | Reserve | Set aside |",
              "|---|---:|---:|---:|---:|"]
    lines += [f"| {t['month']} | {t['ytd_realized']} | {t['estimated_tax']} | {t['reserve']} | {t['set_aside_now']} |"
              for t in r.tax_log]
    lines += ["", "## Sample of the agents' message log", ""]
    trade_day = next((m["day"] for m in r.log if m["message"] == "Orders" and isinstance(m["body"], list)), None)
    set_aside = next((m for m in r.log if m["message"] == "MonthlySetAside" and m["body"]["set_aside_now"] != "0.00"),
                     None)
    sample = [m for m in r.log if m["day"] == trade_day] if trade_day else r.log[:5]
    if trade_day:
        # what happened to that order at the next session (fill, or unfilled because the open was outside the limit)
        sample += [m for m in r.log if m["agent"] == "Execution" and m["day"] > trade_day][:1]
    if set_aside:
        sample.append(set_aside)
    for m in sample:
        lines.append(f"- `{m['day']}` **{m['agent']}** → {m['message']}: {str(m['body'])[:400]}")
    return "\n".join(lines) + "\n"
