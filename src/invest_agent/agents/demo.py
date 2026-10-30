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
from .council import Council
from .edge import EdgeConfig, Verdict
from .signals import planted_trend_series, synthetic_calendar
from .team import (DataResearchAgent, Orchestrator, PortfolioManagerAgent, RiskComplianceAgent, RiskLimits,
                   SimResult, StrategyBuilderAgent, TaxManagerAgent)

CA_IDS = ["HYP-CA-EQ", "HYP-INTL-EQ", "HYP-CA-BOND"]  # CAD synthetic instruments


def build_and_run(*, start: date, end: date, trade_from: date, capital: Decimal, planted_edge: bool = False,
                  seed: int = 7, account_type: AccountType = AccountType.NON_REGISTERED,
                  other_income: Decimal = Decimal("5000"), provincial_rate: Decimal = Decimal("0.0505"),
                  readers=(), council: bool = True, daily_loss_limit: Decimal | None = None,
                  daily_loss_fraction: Decimal | None = None, monthly_loss_fraction: Decimal | None = None,
                  province: str | None = None) -> SimResult:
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
    limits = RiskLimits(account_type=account_type, daily_loss_limit=daily_loss_limit,
                        daily_loss_fraction=daily_loss_fraction, monthly_loss_fraction=monthly_loss_fraction)
    orch = Orchestrator(
        DataResearchAgent(prices, cal, ids, readers=readers),
        StrategyBuilderAgent(prices, cal, ids, costs, edge_cfg=EdgeConfig()),
        RiskComplianceAgent(limits),
        PortfolioManagerAgent(limits.max_position_fraction),
        TaxManagerAgent(TaxProfile(year=2026, province=province, other_income_estimate=other_income,
                                   provincial_marginal_rate=provincial_rate, floor_rate=Decimal("0.25"))),
        prices, costs, capital, council=Council() if council else None)
    days = [d for d in trading_days(trade_from, end)]
    return orch.run(days)


def max_drawdown(curve) -> float:
    peak, m = Decimal(0), 0.0
    for _, v in curve:
        peak = max(peak, v)
        if peak:
            m = max(m, float((peak - v) / peak))
    return m


def report_md(r: SimResult, *, title: str) -> str:
    pnl = r.end_equity - r.start_cash
    lines = [f"# {title}", "",
             "> SYNTHETIC DATA, PAPER ONLY. Demonstrates how the agents interact and how the profit detector "
             "behaves; it is not evidence that any strategy will make money.", "",
             f"- Start cash: {r.start_cash} CAD; end equity: {round_money(r.end_equity, 'CAD')} CAD "
             f"(change {round_money(pnl, 'CAD')}); worst drawdown {max_drawdown(r.equity_curve):.1%}",
             f"- Paper trades: {r.trades}; realized P&L: {round_money(r.realized, 'CAD')} CAD; "
             f"tax reserve held: {round_money(r.tax_reserve, 'CAD')} CAD",
             f"- Risk blocks by reason: {r.blocked or 'none'}",
             f"- Council verdicts: {r.council_verdicts or 'none (no drafted orders)'}; arguments discarded by the "
             f"hallucination filter: {r.discarded_arguments}",
             f"- Days the portfolio manager could not afford one share of a signalled stock: {r.cannot_afford}", "",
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
    lines += ["", "## Reflection (suggestions only; never applied automatically)", ""]
    lines += [f"- {x}" for x in r.reflection]
    lines += ["", "## Sample of the agents' message log", ""]
    trade_day = next((m["day"] for m in r.log if m["message"] == "Orders" and isinstance(m["body"], list)), None)
    set_aside = next((m for m in r.log if m["message"] == "MonthlySetAside" and m["body"]["set_aside_now"] != "0.00"),
                     None)
    sample = [m for m in r.log if m["day"] == trade_day] if trade_day else r.log[:5]
    council_day = next((m["day"] for m in r.log if m["agent"] == "Council" and m["body"]["verdict"] != "APPROVE"
                        and m["day"] != trade_day), None)
    if council_day:
        sample += [m for m in r.log if m["day"] == council_day and m["agent"] == "Council"][:2]
    if trade_day:
        # what happened to that order at the next session (fill, or unfilled because the open was outside the limit)
        sample += [m for m in r.log if m["agent"] == "Execution" and m["day"] > trade_day][:1]
    if set_aside:
        sample.append(set_aside)
    for m in sample:
        lines.append(f"- `{m['day']}` **{m['agent']}** → {m['message']}: {str(m['body'])[:400]}")
    return "\n".join(lines) + "\n"


def capital_scaling(capitals: list[Decimal], **kw) -> str:
    """Same data and rules at different starting capital: what changes is affordability, not % skill."""
    rows = ["| Start capital | End equity | Return | Worst drawdown | Paper trades | Days unable to afford 1 share |",
            "|---:|---:|---:|---:|---:|---:|"]
    for c in capitals:
        r = build_and_run(capital=c, **kw)
        ret = (r.end_equity / r.start_cash - 1) * 100
        rows.append(f"| {c} | {round_money(r.end_equity, 'CAD')} | {ret:+.1f}% | {max_drawdown(r.equity_curve):.1%} | "
                    f"{r.trades} | {r.cannot_afford} |")
    return "\n".join(rows) + "\n"
