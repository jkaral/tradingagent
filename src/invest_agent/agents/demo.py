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
from dataclasses import dataclass

from .council import Council, NeutralChair
from .edge import EdgeConfig, Verdict
from .signals import EventCalendar, planted_trend_series, synthetic_calendar
from .team import (DataResearchAgent, Orchestrator, PortfolioManagerAgent, RiskComplianceAgent, RiskLimits,
                   SimResult, StrategyBuilderAgent, TaxManagerAgent)

CA_IDS = ["HYP-CA-EQ", "HYP-INTL-EQ", "HYP-CA-BOND"]  # CAD synthetic instruments


def build_and_run(*, start: date, end: date, trade_from: date, capital: Decimal, planted_edge: bool = False,
                  seed: int = 7, account_type: AccountType = AccountType.NON_REGISTERED,
                  other_income: Decimal = Decimal("5000"), provincial_rate: Decimal = Decimal("0.0505"),
                  readers=(), council: bool = True, daily_loss_limit: Decimal | None = None,
                  daily_loss_fraction: Decimal | None = None, monthly_loss_fraction: Decimal | None = None,
                  province: str | None = None, params: dict | None = None, world: "World | None" = None) -> SimResult:
    w = world or build_world(start, end, seed=seed, planted_edge=planted_edge)
    p = CHAMPION_PARAMS | (params or {})
    cal = EventCalendar(w.calendar.events, earnings_window_days=int(p["research.earnings_window_days"]))
    costs = CostModel(fx_cost_bps=Decimal("0"))
    limits = RiskLimits(account_type=account_type, daily_loss_limit=daily_loss_limit,
                        daily_loss_fraction=daily_loss_fraction, monthly_loss_fraction=monthly_loss_fraction,
                        max_position_fraction=Decimal(str(p["risk.max_position_fraction"])))
    orch = Orchestrator(
        DataResearchAgent(w.prices, cal, w.ids, readers=readers, max_stale_hours=float(p["research.max_stale_hours"])),
        StrategyBuilderAgent(w.prices, cal, w.ids, costs, edge_cfg=EdgeConfig()),
        RiskComplianceAgent(limits),
        PortfolioManagerAgent(limits.max_position_fraction, Decimal(str(p["pm.limit_tolerance_bps"]))),
        TaxManagerAgent(TaxProfile(year=2026, province=province, other_income_estimate=other_income,
                                   provincial_marginal_rate=provincial_rate, floor_rate=Decimal("0.25"))),
        w.prices, costs, capital,
        council=Council(chair=NeutralChair(approve_margin=float(p["council.approve_margin"]))) if council else None)
    days = [d for d in trading_days(trade_from, end)]
    return orch.run(days)


# Parameters a challenger may vary (the champion's current values). Anything else needs a code change.
CHAMPION_PARAMS: dict = {
    "council.approve_margin": 1.0,
    "pm.limit_tolerance_bps": 25,
    "research.earnings_window_days": 1,
    "research.max_stale_hours": 96,
    "risk.max_position_fraction": 0.5,
}


@dataclass
class World:
    prices: PriceBook
    calendar: EventCalendar
    ids: list[str]
    benchmark: dict  # date -> close of the SYNTHETIC VFV stand-in


def build_world(start: date, end: date, *, seed: int = 7, planted_edge: bool = False) -> World:
    from ..synthetic import DEFAULT_SPECS

    specs = {k: v for k, v in DEFAULT_SPECS.items() if k in CA_IDS}
    obs, fx = generate(start, end, seed=seed, specs=specs)
    ids = list(CA_IDS)
    if planted_edge:
        obs += planted_trend_series("HYP-TREND", start, end, seed=seed + 1)
        ids.append("HYP-TREND")
    bench_obs, _ = generate(start, end, seed=seed + 100, specs={"BENCH-VFV": ("CAD", "100.00", 0.08, 0.15)})
    from .signals import TOR as _TOR

    bench = {o.observed_at.astimezone(_TOR).date(): o.close for o in bench_obs}
    return World(PriceBook(obs, fx), synthetic_calendar(start, end, ids), ids, bench)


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


def learning_loop(*, start: date, end: date, trade_from: date, capital: Decimal, planted_edge: bool = False,
                  seed: int = 7, criteria=None, extra_specs=(), **kw) -> str:
    """Champion run -> post-mortems -> challengers -> shadow runs -> promotion decisions (SYNTHETIC data)."""
    from ..scorecard import SuccessCriteria, evaluate as score
    from .challengers import compare, from_postmortems
    from .postmortem import summarize

    criteria = criteria or SuccessCriteria()
    w = build_world(start, end, seed=seed, planted_edge=planted_edge)
    champ = build_and_run(start=start, end=end, trade_from=trade_from, capital=capital, world=w, **kw)
    specs = from_postmortems(champ.postmortems, CHAMPION_PARAMS) + list(extra_specs)
    rows = []
    for s in specs:
        r = build_and_run(start=start, end=end, trade_from=trade_from, capital=capital, world=w,
                          params={s.param: s.value}, **kw)
        rows.append(compare(s, champ.equity_curve, r.equity_curve, r.trades, len(specs), w.benchmark, criteria))
    dates = [d for d, _ in champ.equity_curve if d in w.benchmark]
    vals = [v for d, v in champ.equity_curve if d in w.benchmark]
    sc = score(criteria, dates, vals, [Decimal(0)] * len(vals), [w.benchmark[d] for d in dates])
    lines = ["# Learning loop report (SYNTHETIC data, shadow only)", "",
             "> Champion = current parameters. Challengers come from post-mortems of losing trades and run on the "
             "same data without trading. Nothing is applied automatically.", "",
             f"## Champion scorecard vs VFV (synthetic stand-in): **{sc.verdict}**", ""]
    lines += [f"- {r.name}: {'PASS' if r.passed else 'FAIL' if r.passed is False else 'n/a'}: {r.measured} "
              f"(limit {r.limit})" for r in sc.results]
    lines += ["", f"## Post-mortems of losing trades ({len(champ.postmortems)})", "",
              f"By cause: {summarize(champ.postmortems) or 'no losing round trips'}", "",
              "| Instrument | Held | P&L | Cause | Lesson | Proposed challenger |", "|---|---|---:|---|---|---|"]
    for p in champ.postmortems:
        ch = f"{p.proposed_challenger['param']}={p.proposed_challenger['value']}" if p.proposed_challenger else "-"
        lines.append(f"| {p.instrument_id} | {p.entry_day} to {p.exit_day} | {round_money(p.pnl, 'CAD')} | {p.cause} | "
                     f"{p.lesson} | {ch} |")
    lines += ["", f"## Challengers ({len(rows)}; significance adjusted for all of them)", "",
              "| Challenger | Days | Trades | Champion | Challenger | p adj. | Scorecard | Decision | Why |",
              "|---|---:|---:|---:|---:|---:|---|---|---|"]
    for c in rows:
        lines.append(f"| {c.spec.param}={c.spec.value} ({c.spec.origin}) | {c.days} | {c.challenger_trades} | "
                     f"{c.champion_return:+.1%} | {c.challenger_return:+.1%} | {c.p_adjusted:.3f} | "
                     f"{c.scorecard_verdict} | **{c.decision}** | {'; '.join(c.reasons)} |")
    if not rows:
        lines.append("| none: no losing trade produced a testable fix | | | | | | | | |")
    return "\n".join(lines) + "\n"
