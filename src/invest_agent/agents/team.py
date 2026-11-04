"""The five agents and the orchestrator (PAPER simulation only).

Message flow for each daily cycle (decision after the close, fills at next open):

    DataResearchAgent ──ResearchBrief──► StrategyBuilderAgent ──Signals──► RiskComplianceAgent
          ▲ (optional LLM readers,             (edge-tested rules only;         (BLOCK / ALLOW per signal)
          │  caution flags only)                others recorded as SHADOW)               │
          │                                                                               ▼
    TaxManagerAgent ◄──Fills/realized P&L── paper fills ◄──Orders── RiskComplianceAgent ◄── PortfolioManagerAgent
    (monthly set-aside; reserve shrinks           (final pre-trade check)                (sizing, whole shares)
     the capital the PM may use)

Authority: an LLM can only add caution flags (which block new entries); it can
never create a signal, size an order, approve one or see credentials. Every
message is appended to ``Orchestrator.log`` so a cycle can be replayed and read.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time
from decimal import ROUND_DOWN, Decimal

from ..costs import BPS, CostModel
from ..marketdata import PriceBook
from ..money import ZERO, round_money
from ..research import Budget, ModelClient, run_research
from ..schemas import AccountType, Outcome, Side
from ..tax_reserve import TaxProfile, estimate
from .council import Council, CouncilDecision, EvidencePacket
from .edge import EdgeConfig, EdgeReport, Verdict, evaluate
from .postmortem import ClosedTrade, PostMortem, TradeContext, classify
from .reflection import ReflectionLog
from .signals import STRATEGIES, TOR, EventCalendar, Rule, bars_as_of, run_rule
from .tradeplan import OpenPlan, PlanOutcome, PlanRules, Planner, TradePlan, exit_check, realized_r

# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------


@dataclass
class InstrumentBrief:
    last_close: float
    ret_20d: float
    vol_20d: float
    bars: int
    stale_hours: float


@dataclass
class ResearchBrief:
    as_of: datetime
    instruments: dict[str, InstrumentBrief]
    caution: dict[str, list[str]]  # instrument -> reasons (blocks NEW entries)
    events_next_session: list[str]
    llm_status: list[str] = field(default_factory=list)


@dataclass
class Signal:
    strategy: str
    instrument_id: str
    exposure: float  # desired exposure next session: 1 = long, 0 = flat
    mode: str  # LIVE_PAPER (edge-tested) or SHADOW (recorded only)


@dataclass
class RiskDecision:
    instrument_id: str
    strategy: str
    outcome: Outcome
    reasons: list[str]


@dataclass
class OrderIntent:
    instrument_id: str
    side: Side
    quantity: Decimal
    limit_price: Decimal
    reason: str


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------


class DataResearchAgent:
    def __init__(self, prices: PriceBook, calendar: EventCalendar, instrument_ids: list[str], *,
                 max_stale_hours: float = 96.0, readers: list[ModelClient] = (), consensus_k: int = 2,
                 budget: Budget | None = None):
        self.prices, self.calendar, self.ids = prices, calendar, instrument_ids
        self.max_stale_hours = max_stale_hours
        self.readers, self.k = list(readers), consensus_k
        self.budget = budget or Budget(Decimal("0"))

    def brief(self, as_of: datetime, next_session: date | None) -> ResearchBrief:
        inst, caution = {}, {}
        for iid in self.ids:
            bars = bars_as_of(self.prices, iid, as_of)
            if len(bars) < 22:
                caution.setdefault(iid, []).append("INSUFFICIENT_HISTORY")
                continue
            c = [b.close for b in bars[-21:]]
            rets = [c[i] / c[i - 1] - 1 for i in range(1, len(c))]
            m = sum(rets) / len(rets)
            sd = math.sqrt(sum((r - m) ** 2 for r in rets) / (len(rets) - 1))
            stale = (as_of - bars[-1].available_at).total_seconds() / 3600
            inst[iid] = InstrumentBrief(c[-1], c[-1] / c[0] - 1, sd, len(bars), stale)
            if stale > self.max_stale_hours:
                caution.setdefault(iid, []).append(f"STALE_DATA:{stale:.0f}h")
            if sd and abs(rets[-1]) > 4 * sd:
                caution.setdefault(iid, []).append("ABNORMAL_MOVE: check news/corporate action")
            if next_session:
                for e in self.calendar.blackout(iid, next_session, as_of):
                    caution.setdefault(iid, []).append(f"EVENT_BLACKOUT:{e.kind}:{e.day}")
        events = [f"{e.kind}:{e.instrument_id or 'MARKET'}:{e.day}" for e in self.calendar.known_as_of(as_of)
                  if next_session and e.day == next_session]
        llm_status = self._llm_caution(as_of, caution)
        return ResearchBrief(as_of, inst, caution, events, llm_status)

    def _llm_caution(self, as_of: datetime, caution: dict[str, list[str]]) -> list[str]:
        """Optional LLM readers. They can only ADD caution, and only by consensus of k readers."""
        if not self.readers:
            return ["no LLM readers configured (budget $0)"]
        votes: dict[str, int] = {}
        status = []
        prompt = "Summarise material risks for: " + ", ".join(self.ids) + f" as of {as_of.date()} (facts with sources)."
        for r in self.readers:
            note, st = run_research(r, self.budget, prompt, as_of, set(self.ids))
            status.append(st)
            if note is None:
                continue
            for s in note.suggestions:
                if s.topic in ("WATCH", "DATA_QUALITY"):
                    for iid in note.subject_instrument_ids:
                        votes[iid] = votes.get(iid, 0) + 1
        for iid, n in votes.items():
            if n >= self.k:
                caution.setdefault(iid, []).append(f"LLM_CONSENSUS_CAUTION:{n}/{len(self.readers)}")
        return status


class StrategyBuilderAgent:
    """Tests every (rule, instrument) for an after-cost edge using only data known at the time,
    re-tests on the first session of each month, and emits signals only for rules that pass.
    Every rule is counted as a trial so the edge test corrects for searching."""

    def __init__(self, prices: PriceBook, calendar: EventCalendar, instrument_ids: list[str], costs: CostModel,
                 rules: dict[str, Rule] | None = None, edge_cfg: EdgeConfig = EdgeConfig()):
        self.prices, self.calendar, self.ids = prices, calendar, instrument_ids
        self.rules = rules or STRATEGIES
        self.cost = float((costs.assumed_half_spread_bps + costs.slippage_bps) / BPS)
        self.edge_cfg = edge_cfg
        self.reports: dict[tuple[str, str], EdgeReport] = {}
        self.tested_month: tuple[int, int] | None = None

    @property
    def n_trials(self) -> int:
        return len(self.rules) * len(self.ids)

    def retest(self, as_of: datetime) -> list[EdgeReport]:
        self.reports = {}
        for iid in self.ids:
            bars = bars_as_of(self.prices, iid, as_of)
            for name, rule in self.rules.items():
                s = run_rule(rule, bars, self.cost, instrument_id=iid, calendar=self.calendar)
                self.reports[(name, iid)] = evaluate(f"{name}:{iid}", s.net, s.asset, s.exposure, s.trades,
                                                     self.n_trials, self.edge_cfg)
        self.tested_month = (as_of.year, as_of.month)
        return list(self.reports.values())

    def signals(self, as_of: datetime, held: dict[str, float]) -> list[Signal]:
        if self.tested_month != (as_of.year, as_of.month):
            self.retest(as_of)
        out = []
        closes_by_iid: dict[str, list[float]] = {}
        for (name, iid), rep in sorted(self.reports.items()):
            if iid not in closes_by_iid:
                closes_by_iid[iid] = [b.close for b in bars_as_of(self.prices, iid, as_of)]
            closes = closes_by_iid[iid]
            e = self.rules[name](closes, len(closes) - 1, held.get(iid, 0.0)) if closes else 0.0
            mode = "LIVE_PAPER" if rep.verdict is Verdict.CANDIDATE_EDGE else "SHADOW"
            out.append(Signal(name, iid, e, mode))
        return out


@dataclass
class RiskLimits:
    account_type: AccountType = AccountType.NON_REGISTERED
    max_position_fraction: Decimal = Decimal("0.5")
    max_orders_per_day: int = 4
    daily_loss_limit: Decimal | None = None  # CAD; None = not yet decided (would block live)
    daily_loss_fraction: Decimal | None = None  # fraction of start-of-day equity, e.g. 0.10
    monthly_loss_fraction: Decimal | None = None  # fraction of start-of-month equity, e.g. 0.10

    def effective_daily_loss_limit(self, start_of_day_equity: Decimal) -> Decimal | None:
        """The SMALLER of the dollar limit and the percentage limit (either may be unset)."""
        limits = [x for x in (self.daily_loss_limit,
                              start_of_day_equity * self.daily_loss_fraction if self.daily_loss_fraction else None)
                  if x is not None]
        return min(limits) if limits else None
    drawdown_pause: Decimal = Decimal("0.25")
    min_price: Decimal = Decimal("1.00")  # no penny stocks
    plan_rules: PlanRules | None = None  # trade plan + reward-to-risk hard gate (None = off)


class RiskComplianceAgent:
    def __init__(self, limits: RiskLimits, kill_switch: bool = False):
        self.limits, self.kill_switch = limits, kill_switch

    def review_signals(self, signals: list[Signal], brief: ResearchBrief, *, paused: str | None) -> list[RiskDecision]:
        out = []
        for s in signals:
            if s.mode != "LIVE_PAPER":
                continue
            reasons = []
            if self.limits.account_type is not AccountType.NON_REGISTERED:
                reasons.append("ACTIVE_STRATEGY_REQUIRES_NON_REGISTERED_ACCOUNT (TFSA business-income risk)")
            if self.kill_switch:
                reasons.append("KILL_SWITCH")
            if paused and s.exposure > 0:
                reasons.append(f"PAUSED:{paused}")  # a loss-limit pause stops NEW entries; exits stay allowed
            if s.exposure > 0 and s.instrument_id in brief.caution:
                reasons += [f"NEW_ENTRY_BLOCKED:{c}" for c in brief.caution[s.instrument_id]]
            ib = brief.instruments.get(s.instrument_id)
            if ib is None:
                reasons.append("NO_RESEARCH_DATA")
            elif Decimal(str(ib.last_close)) < self.limits.min_price:
                reasons.append("BELOW_MIN_PRICE")
            # Exits (exposure 0) are never blocked by caution: reducing risk is always allowed.
            blocking = [r for r in reasons if s.exposure > 0 or not r.startswith("NEW_ENTRY_BLOCKED")]
            out.append(RiskDecision(s.instrument_id, s.strategy, Outcome.BLOCK if blocking else Outcome.ALLOW, blocking))
        return out

    def check_orders(self, orders: list[OrderIntent], *, equity: Decimal, spendable: Decimal,
                     holdings: dict[str, Decimal]) -> tuple[list[OrderIntent], list[str]]:
        ok, notes, spent = [], [], ZERO
        sides: dict[str, set] = {}
        for o in orders:
            sides.setdefault(o.instrument_id, set()).add(o.side)
        for o in orders:
            n = o.quantity * o.limit_price
            if len(sides[o.instrument_id]) > 1:
                notes.append(f"BLOCK {o.instrument_id}: buy and sell same day (wash-trade guard)")
                continue
            if len(ok) >= self.limits.max_orders_per_day:
                notes.append(f"BLOCK {o.instrument_id}: max {self.limits.max_orders_per_day} orders/day")
                continue
            if o.quantity != o.quantity.to_integral_value():
                notes.append(f"BLOCK {o.instrument_id}: whole shares only for CAD-listed securities")
                continue
            if o.side is Side.SELL and o.quantity > holdings.get(o.instrument_id, ZERO):
                notes.append(f"BLOCK {o.instrument_id}: sell exceeds holdings (no shorting)")
                continue
            if o.side is Side.BUY:
                if n > equity * self.limits.max_position_fraction:
                    notes.append(f"BLOCK {o.instrument_id}: position above {self.limits.max_position_fraction} of equity")
                    continue
                if spent + n > spendable:
                    notes.append(f"BLOCK {o.instrument_id}: insufficient cash after tax reserve (no margin)")
                    continue
                spent += n
            ok.append(o)
        if self.limits.daily_loss_limit is None and self.limits.daily_loss_fraction is None:
            notes.append("NOTE: daily loss limit not set; required before any live use")
        return ok, notes


class PortfolioManagerAgent:
    def __init__(self, max_position_fraction: Decimal, limit_tolerance_bps: Decimal = Decimal("25")):
        self.max_frac, self.tol = max_position_fraction, limit_tolerance_bps / BPS

    def plan(self, allowed: list[Signal], brief: ResearchBrief, holdings: dict[str, Decimal],
             investable: Decimal) -> tuple[list[OrderIntent], list[str]]:
        notes = []
        longs = sorted({s.instrument_id for s in allowed if s.exposure > 0})
        exits = {s.instrument_id for s in allowed if s.exposure == 0}
        per = min(self.max_frac, Decimal(1) / len(longs)) if longs else ZERO
        orders = []
        for iid in sorted(set(holdings) | set(longs)):
            ib = brief.instruments.get(iid)
            if ib is None:
                continue
            px = Decimal(str(ib.last_close))
            cur = holdings.get(iid, ZERO)
            if iid in longs:
                lim = (px * (1 + self.tol)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
                tgt = (investable * per / lim).to_integral_value(rounding=ROUND_DOWN)
                if tgt == 0 and cur == 0:
                    notes.append(f"{iid}: capital {round_money(investable * per, 'CAD')} cannot buy one share at {lim}")
                if tgt > cur:
                    orders.append(OrderIntent(iid, Side.BUY, tgt - cur, lim, "edge-tested signal: long"))
            elif iid in exits and cur > 0:
                lim = (px * (1 - self.tol)).quantize(Decimal("0.01"))
                orders.append(OrderIntent(iid, Side.SELL, cur, lim, "edge-tested signal: exit"))
        return orders, notes


class TaxManagerAgent:
    """Average-cost realized P&L and a monthly set-aside using tax_reserve.estimate."""

    def __init__(self, profile: TaxProfile):
        self.profile = profile
        self.avg_cost: dict[str, Decimal] = {}
        self.qty: dict[str, Decimal] = {}
        self.realized: list[tuple[date, Decimal]] = []
        self.reserve = ZERO
        self.year: int | None = None

    def on_fill(self, day: date, iid: str, side: Side, qty: Decimal, price: Decimal, fees: Decimal) -> None:
        q0, c0 = self.qty.get(iid, ZERO), self.avg_cost.get(iid, ZERO)
        if side is Side.BUY:
            self.avg_cost[iid] = (q0 * c0 + qty * price + fees) / (q0 + qty)
            self.qty[iid] = q0 + qty
        else:
            self.realized.append((day, qty * (price - c0) - fees))
            self.qty[iid] = q0 - qty

    def month_end(self, day: date) -> dict:
        if self.year != day.year:
            self.year, self.reserve = day.year, ZERO  # previous year's reserve is handled at filing, by you
        ytd = sum((p for d, p in self.realized if d.year == day.year), ZERO)
        est = estimate(self.profile, ytd)
        change = max(est.reserve_target - self.reserve, ZERO)
        self.reserve += change
        return {"month": f"{day:%Y-%m}", "ytd_realized": str(round_money(ytd, "CAD")),
                "estimated_tax": str(est.estimated_tax), "reserve": str(round_money(self.reserve, "CAD")),
                "set_aside_now": str(round_money(change, "CAD")), "notes": est.notes}


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------


@dataclass
class SimResult:
    start_cash: Decimal
    end_equity: Decimal
    trades: int
    realized: Decimal
    tax_reserve: Decimal
    blocked: dict[str, int]
    edge_reports: list[EdgeReport]
    tax_log: list[dict]
    log: list[dict]
    equity_curve: list[tuple[date, Decimal]]
    council_verdicts: dict[str, int] = field(default_factory=dict)
    discarded_arguments: int = 0
    reflection: list[str] = field(default_factory=list)
    cannot_afford: int = 0
    postmortems: list[PostMortem] = field(default_factory=list)
    plan_outcomes: list[PlanOutcome] = field(default_factory=list)
    plan_rejections: dict[str, int] = field(default_factory=dict)
    paused_days: dict[str, int] = field(default_factory=dict)
    dividends: Decimal = Decimal(0)
    fees: Decimal = Decimal(0)


class Orchestrator:
    def __init__(self, research: DataResearchAgent, builder: StrategyBuilderAgent, risk: RiskComplianceAgent,
                 pm: PortfolioManagerAgent, tax: TaxManagerAgent, prices: PriceBook, costs: CostModel,
                 cash: Decimal, council: Council | None = None, reflection: ReflectionLog | None = None,
                 planner: Planner | None = None, dividends: dict[str, dict[date, Decimal]] | None = None,
                 fee_rate: dict[str, Decimal] | None = None):
        self.research, self.builder, self.risk, self.pm, self.tax = research, builder, risk, pm, tax
        self.council, self.reflection = council, reflection or ReflectionLog()
        self._entry_args: dict[str, list[str]] = {}
        self._council_sized: set[str] = set()  # positions the council sized; no daily top-ups
        self._open_ctx: dict[str, TradeContext] = {}
        self.postmortems: list[PostMortem] = []
        self.prices, self.costs = prices, costs
        self.cash, self.holdings = cash, {}
        self.log: list[dict] = []
        self.planner = planner
        self.dividends = dividends or {}  # instrument -> ex-date -> cash per share (CAD)
        self.fee_rate = fee_rate or {}  # instrument -> fee as a fraction of notional per side (e.g. FX conversion)
        self.dividends_received = ZERO
        self.fees_paid = ZERO
        self._pending_plans: dict[str, TradePlan] = {}
        self._open_plans: dict[str, OpenPlan] = {}
        self.plan_outcomes: list[PlanOutcome] = []
        self.plan_rejections: dict[str, int] = {}
        self.paused_days: dict[str, int] = {}

    def _say(self, day: date, agent: str, kind: str, body) -> None:
        self.log.append({"day": str(day), "agent": agent, "message": kind,
                         "body": body if isinstance(body, (dict, list, str)) else asdict(body)})

    def run(self, days: list[date], *, verbose_days: int = 3) -> SimResult:
        start_cash, trades, blocked = self.cash, 0, {}
        verdicts: dict[str, int] = {}
        discarded = cannot_afford = 0
        curve, peak, paused = [], ZERO, None
        month_start_equity: Decimal | None = None
        adverse = (self.costs.assumed_half_spread_bps + self.costs.slippage_bps) / BPS
        tax_log = []
        prev_equity = None
        for i, d in enumerate(days[:-1]):
            nxt = days[i + 1]
            as_of = datetime.combine(d, time(18, 30), TOR)  # after end-of-day data is published
            brief = self.research.brief(as_of, nxt)
            held_expo = {k: 1.0 for k, v in self.holdings.items() if v > 0}
            sigs = self.builder.signals(as_of, held_expo)
            decisions = self.risk.review_signals(sigs, brief, paused=paused)
            for dec in decisions:
                for r in dec.reasons:
                    key = r.split(":")[0]
                    blocked[key] = blocked.get(key, 0) + 1
            allowed_keys = {(x.strategy, x.instrument_id) for x in decisions if x.outcome is Outcome.ALLOW}
            allowed = [s for s in sigs if (s.strategy, s.instrument_id) in allowed_keys]
            equity = self.cash + sum((q * Decimal(str(brief.instruments[k].last_close))
                                      for k, q in self.holdings.items() if q and k in brief.instruments), ZERO)
            investable = max(equity - self.tax.reserve, ZERO)
            orders, pm_notes = self.pm.plan(allowed, brief, self.holdings, investable)
            cannot_afford += sum(1 for n in pm_notes if "cannot buy one share" in n)
            if paused:
                self.paused_days[paused] = self.paused_days.get(paused, 0) + 1
            if self.planner is not None:
                orders = self._plan_step(orders, as_of, d, equity, max(self.cash - self.tax.reserve, ZERO))
            council_decisions: list[CouncilDecision] = []
            if self.council is not None:
                drawdown = float((peak - equity) / peak) if peak > 0 else 0.0
                orders, council_decisions = self._council_step(orders, brief, equity, drawdown, adverse)
                for cd in council_decisions:
                    verdicts[cd.verdict] = verdicts.get(cd.verdict, 0) + 1
                    discarded += len(cd.discarded)
            ok, risk_notes = self.risk.check_orders(orders, equity=equity,
                                                    spendable=max(self.cash - self.tax.reserve, ZERO),
                                                    holdings=self.holdings)
            if i < verbose_days or orders:
                self._say(d, "DataResearch", "ResearchBrief", {"caution": brief.caution,
                                                               "events_next_session": brief.events_next_session,
                                                               "llm": brief.llm_status})
                self._say(d, "StrategyBuilder", "Signals", [asdict(s) for s in sigs if s.mode == "LIVE_PAPER"]
                          or "no edge-tested signals (shadow only)")
                self._say(d, "RiskCompliance", "SignalDecisions", [asdict(x) for x in decisions])
                self._say(d, "PortfolioManager", "Orders", [asdict(o) for o in orders] or pm_notes or "no change")
                for cd in council_decisions:
                    self._say(d, "Council", "Decision", {
                        "instrument": cd.instrument_id, "drafted": cd.drafted, "verdict": cd.verdict,
                        "size_fraction": round(cd.size_fraction, 2), "bull": cd.bull_score, "bear": cd.bear_score,
                        "rationale": cd.rationale, "discarded": cd.discarded,
                        "arguments": [f"{a.member}/{a.stance}: {a.claim}" for a in cd.arguments]})
                self._say(d, "RiskCompliance", "PreTradeCheck", {"approved": len(ok), "notes": risk_notes,
                                                                  "orders": [asdict(x) for x in ok]})
            # Cash dividends: holders before the ex-date open receive them (a sale at that open still does).
            for iid, q in sorted(self.holdings.items()):
                amt = self.dividends.get(iid, {}).get(nxt)
                if amt and q > 0:
                    self.cash += q * amt
                    self.dividends_received += q * amt
                    self._say(nxt, "Execution", "Dividend", f"{iid}: {q} x {amt} = {round_money(q * amt, 'CAD')} CAD")
            # Paper fills at next open; a limit order fills only if the open (with adverse costs) is inside it.
            for o in ok:
                bar = next((b for b in bars_as_of(self.prices, o.instrument_id,
                                                  datetime.combine(nxt, time(23, 59), TOR)) if b.day == nxt), None)
                if bar is None:
                    continue
                opn = Decimal(str(bar.open))
                pplan = self._pending_plans.get(o.instrument_id) if o.side is Side.BUY else None
                if pplan is not None and float(opn) <= pplan.stop:
                    self._say(nxt, "Execution", "Unfilled",
                              f"BUY {o.instrument_id}: open {opn} at or below plan stop {pplan.stop:.2f}")
                    continue
                px = (opn * (1 + adverse) if o.side is Side.BUY else opn * (1 - adverse)).quantize(Decimal("0.0001"))
                if (o.side is Side.BUY and px > o.limit_price) or (o.side is Side.SELL and px < o.limit_price):
                    self._say(nxt, "Execution", "Unfilled", f"{o.side} {o.instrument_id} open {opn} vs limit {o.limit_price}")
                    continue
                was_flat = self.holdings.get(o.instrument_id, ZERO) == ZERO
                fee = (o.quantity * px * self.fee_rate.get(o.instrument_id, ZERO)).quantize(Decimal("0.0001"))
                self.fees_paid += fee
                if o.side is Side.BUY:
                    self.cash -= o.quantity * px + fee
                    self.holdings[o.instrument_id] = self.holdings.get(o.instrument_id, ZERO) + o.quantity
                else:
                    self.cash += o.quantity * px - fee
                    self.holdings[o.instrument_id] -= o.quantity
                self.tax.on_fill(nxt, o.instrument_id, o.side, o.quantity, px, fee)
                if pplan is not None and was_flat:
                    self._open_plans[o.instrument_id] = OpenPlan(pplan, nxt, float(px), int(o.quantity))
                closes_plan = (o.side is Side.SELL and self.holdings[o.instrument_id] == ZERO
                               and o.instrument_id in self._open_plans)
                if o.side is Side.BUY and was_flat:
                    self.reflection.on_open(o.instrument_id, nxt, self._entry_args.get(o.instrument_id, []))
                    rep = self._best_report(o.instrument_id)
                    ib = brief.instruments.get(o.instrument_id)
                    self._open_ctx[o.instrument_id] = TradeContext(
                        o.instrument_id, nxt, px, Decimal(str(ib.last_close)) if ib else px, adverse,
                        list(brief.caution.get(o.instrument_id, [])), ib.vol_20d if ib else 0.0,
                        rep.annualised_net if rep else None, rep.verdict.value if rep else None)
                elif o.side is Side.SELL and self.holdings[o.instrument_id] == ZERO:
                    self.reflection.on_close(o.instrument_id, nxt, self.tax.realized[-1][1])
                    self._council_sized.discard(o.instrument_id)
                    self._post_mortem(o.instrument_id, nxt, px, brief)
                trades += 1
                self._say(nxt, "Execution", "PaperFill", f"{o.side} {o.quantity} {o.instrument_id} @ {px}")
                if closes_plan:  # logged after the fill, so the log reads in the order things happened
                    self._close_plan(o.instrument_id, nxt, float(px), "RULE_EXIT")
            self._pending_plans.clear()
            if self.planner is not None:
                trades += self._plan_exits(nxt, adverse, brief)
            # Daily loss limit and drawdown pause (risk agent's account-level controls)
            if prev_equity is not None:
                lim = self.risk.limits.effective_daily_loss_limit(prev_equity)
                if lim is not None and prev_equity - equity > lim:
                    paused = "DAILY_LOSS_LIMIT"
                    self._say(d, "RiskCompliance", "DailyLossLimit",
                              f"lost {round_money(prev_equity - equity, 'CAD')} vs limit {round_money(lim, 'CAD')}: paused for review")
            peak = max(peak, equity)
            if peak > 0 and (peak - equity) / peak > self.risk.limits.drawdown_pause:
                paused = paused or "DRAWDOWN_REVIEW"
            # Monthly loss limit: measured from the first equity of the month. New entries stop for
            # the rest of the month; exits continue. It cannot guarantee a smaller loss (gaps).
            if month_start_equity is None:
                month_start_equity = equity
            mlf = self.risk.limits.monthly_loss_fraction
            if mlf is not None and month_start_equity > 0 and paused is None:
                if (month_start_equity - equity) / month_start_equity >= mlf:
                    paused = "MONTHLY_LOSS_LIMIT"
                    self._say(d, "RiskCompliance", "MonthlyLossLimit",
                              f"down {(month_start_equity - equity) / month_start_equity:.1%} this month "
                              f"(limit {mlf:.0%}): no new positions until next month; review required")
            prev_equity = equity
            curve.append((d, equity))
            if nxt.month != d.month:
                month_start_equity = None
                if paused == "MONTHLY_LOSS_LIMIT":
                    paused = None  # a new month starts fresh; daily-limit and drawdown pauses still need review
                t = self.tax.month_end(d)
                tax_log.append(t)
                self._say(d, "TaxManager", "MonthlySetAside", t)
        for iid in list(self._open_plans):  # still open at the end: marked at the last close, not a result
            last = self.prices.latest(iid, datetime.combine(days[-1], time(23, 59), TOR))
            self._close_plan(iid, days[-1], float(last.close) if last else self._open_plans[iid].fill_price,
                             "OPEN_AT_END")
        final = curve[-1][1] if curve else self.cash
        realized = sum((p for _, p in self.tax.realized), ZERO)
        return SimResult(start_cash, final, trades, realized, self.tax.reserve, blocked,
                         list(self.builder.reports.values()), tax_log, self.log, curve, verdicts, discarded,
                         self.reflection.suggestions(), cannot_afford, list(self.postmortems),
                         list(self.plan_outcomes), dict(self.plan_rejections), dict(self.paused_days),
                         self.dividends_received, self.fees_paid)

    def _best_report(self, iid: str) -> EdgeReport | None:
        reps = [r for (_, i), r in self.builder.reports.items() if i == iid]
        return max(reps, key=lambda r: (r.verdict is Verdict.CANDIDATE_EDGE, r.annualised_net), default=None)

    def _post_mortem(self, iid: str, exit_day: date, exit_px: Decimal, brief: ResearchBrief) -> None:
        ctx = self._open_ctx.pop(iid, None)
        if ctx is None:
            return
        bars = [b for b in bars_as_of(self.prices, iid, datetime.combine(exit_day, time(23, 59), TOR))
                if ctx.entry_day <= b.day <= exit_day]
        gap = max((abs(b.open / a.close - 1) for a, b in zip(bars, bars[1:])), default=0.0)
        rep = self._best_report(iid)
        ib = brief.instruments.get(iid)
        trade = ClosedTrade(ctx, exit_day, exit_px, Decimal(str(ib.last_close)) if ib else exit_px,
                            self.tax.realized[-1][1], rep.annualised_net if rep else None,
                            rep.verdict.value if rep else None, gap)
        pm = classify(trade, self.research.calendar)
        if pm is not None:
            self.postmortems.append(pm)
            self._say(exit_day, "PostMortem", pm.cause, {"instrument": iid, "pnl": str(round_money(pm.pnl, "CAD")),
                                                         "lesson": pm.lesson, "evidence": pm.evidence,
                                                         "challenger": pm.proposed_challenger})

    # ------------------------------------------------------------------ council
    def _packet(self, iid: str, action: str, brief: ResearchBrief, equity: Decimal, drawdown: float,
                notional: Decimal, adverse: Decimal) -> EvidencePacket:
        reps = [r for (_, i), r in self.builder.reports.items() if i == iid]
        best = max(reps, key=lambda r: (r.verdict is Verdict.CANDIDATE_EDGE, r.annualised_net), default=None)
        ib = brief.instruments.get(iid)
        facts: dict = {"portfolio.drawdown": round(drawdown, 6),
                       "tax.reserve_cad": float(self.tax.reserve),
                       "research.caution": "; ".join(brief.caution.get(iid, []))}
        if ib:
            facts |= {"research.ret_20d": round(ib.ret_20d, 6), "research.vol_20d": round(ib.vol_20d, 6)}
        if best:
            years = max(best.days / 252, 1e-9)
            round_trips = max(best.trades / 2 / years, 1e-9)
            facts |= {"edge.verdict": best.verdict.value, "edge.trades": best.trades,
                      "edge.p_random_control": round(best.p_random_control, 6),
                      "edge.confirmation_mean": round(best.confirmation_mean, 8),
                      "edge.net_minus_buyhold": round(best.annualised_net - best.buy_and_hold_annualised, 6),
                      "edge.expected_gain_per_trade_cad": round(float(notional) * best.annualised_net / round_trips, 4)}
        plan = self._pending_plans.get(iid) if action == "BUY" else None
        if plan is not None:  # the council sees the trade plan and its historical base rates
            facts |= {"plan.reward_risk": round(plan.reward_risk, 6), "plan.expected_r": round(plan.expected_r, 6),
                      "plan.p_target": round(plan.p_target, 6), "plan.p_stop": round(plan.p_stop, 6),
                      "plan.risk_fraction": round(plan.risk_fraction, 6)}
        facts |= {"pm.position_fraction": round(float(notional / equity), 6) if equity else 0.0,
                  "pm.round_trip_cost_cad": round(float(notional * 2 * adverse), 4)}
        return EvidencePacket(iid, action, facts)

    def _council_step(self, orders: list[OrderIntent], brief: ResearchBrief, equity: Decimal, drawdown: float,
                      adverse: Decimal) -> tuple[list[OrderIntent], list[CouncilDecision]]:
        out, decisions = [], []
        ordered = {o.instrument_id for o in orders}
        for o in orders:
            if o.side is Side.BUY and o.instrument_id in self._council_sized and self.holdings.get(o.instrument_id, ZERO) > 0:
                continue  # already holding at the size the council approved: do not top up daily
            cd = self.council.deliberate(self._packet(o.instrument_id, o.side.value, brief, equity, drawdown,
                                                      o.quantity * o.limit_price, adverse))
            decisions.append(cd)
            if cd.verdict in ("APPROVE", "PASS_THROUGH"):
                out.append(o)
            elif cd.verdict == "RESIZE":
                q = (o.quantity * Decimal(str(cd.size_fraction))).to_integral_value(rounding=ROUND_DOWN)
                if q > 0:
                    out.append(OrderIntent(o.instrument_id, o.side, q, o.limit_price, o.reason + "; council resized"))
            if o.side is Side.BUY and cd.verdict in ("APPROVE", "RESIZE"):
                self._entry_args[o.instrument_id] = [f"{a.member}:{a.stance}:{a.claim}" for a in cd.arguments]
                self._council_sized.add(o.instrument_id)
        # Holdings without a drafted order: the council may suggest de-risking (never adding).
        for iid, q in sorted(self.holdings.items()):
            if q <= 0 or iid in ordered or iid not in brief.instruments:
                continue
            px = Decimal(str(brief.instruments[iid].last_close))
            cd = self.council.deliberate(self._packet(iid, "HOLD", brief, equity, drawdown, q * px, adverse))
            if cd.verdict == "SUGGEST_DERISK":
                decisions.append(cd)
                out.append(OrderIntent(iid, Side.SELL, q, (px * (1 - self.pm.tol)).quantize(Decimal("0.01")),
                                       "council de-risk: " + cd.rationale))
        return out, decisions

    # ------------------------------------------------------------------ trade plans
    def _plan_step(self, orders: list[OrderIntent], as_of: datetime, day: date, equity: Decimal,
                   cash_cap: Decimal) -> list[OrderIntent]:
        """Every new entry needs a complete plan that passes the owner's gate; the plan sets the size.
        No top-ups: an instrument already held is not bought again."""
        out = []
        for o in orders:
            if o.side is not Side.BUY:
                out.append(o)
                continue
            if self.holdings.get(o.instrument_id, ZERO) > 0:
                continue
            plan, reasons = self.planner.plan(as_of, o.instrument_id, o.limit_price, equity, cash_cap, day)
            if reasons:
                for r in reasons:
                    k = r.split(":")[0]
                    self.plan_rejections[k] = self.plan_rejections.get(k, 0) + 1
                self._say(day, "RiskCompliance", "PlanRejected", {"instrument": o.instrument_id, "reasons": reasons,
                                                                  "plan": plan.as_dict() if plan else None})
                continue
            q = min(int(o.quantity), plan.quantity)
            if q < plan.quantity:
                per = plan.dollar_risk / plan.quantity
                plan = type(plan)(**{**plan.__dict__, "quantity": q, "dollar_risk": per * q,
                                     "risk_fraction": per * q / float(equity)})
            self._pending_plans[o.instrument_id] = plan
            self._say(day, "PortfolioManager", "TradePlan", plan.as_dict())
            out.append(OrderIntent(o.instrument_id, o.side, Decimal(q), o.limit_price, o.reason + "; sized by plan risk"))
        return out

    def _close_plan(self, iid: str, day: date, exit_px: float, reason: str, beyond: bool = False) -> None:
        op = self._open_plans.pop(iid)
        r = realized_r(op, exit_px)
        self.plan_outcomes.append(PlanOutcome(iid, str(op.entry_day), str(day), reason, op.fill_price, exit_px,
                                              op.quantity, op.plan.reward_risk, r, op.plan.p_target,
                                              reason == "TARGET", beyond, op.plan.as_dict()))
        self._say(day, "Execution", "PlanExit", {"instrument": iid, "reason": reason, "fill": round(op.fill_price, 4),
                                                 "exit": round(exit_px, 4), "realized_r": round(r, 3),
                                                 "planned_rr": round(op.plan.reward_risk, 3), "beyond_plan": beyond})

    def _plan_exits(self, day: date, adverse: Decimal, brief: ResearchBrief) -> int:
        """Stop / target / time stop against the session's bar (execution simulator, not a decision)."""
        n = 0
        for iid in sorted(self._open_plans):
            op = self._open_plans[iid]
            bar = next((b for b in bars_as_of(self.prices, iid, datetime.combine(day, time(23, 59), TOR))
                        if b.day == day), None)
            if bar is None:
                continue
            op.sessions += 1
            ex = exit_check(op, bar, float(adverse), self.planner.rules.max_hold_sessions)
            if ex is None:
                continue
            reason, px, beyond = ex
            q = self.holdings.get(iid, ZERO)
            if q <= 0:
                self._open_plans.pop(iid)
                continue
            dpx = Decimal(str(px)).quantize(Decimal("0.0001"))
            fee = (q * dpx * self.fee_rate.get(iid, ZERO)).quantize(Decimal("0.0001"))
            self.fees_paid += fee
            self.cash += q * dpx - fee
            self.holdings[iid] = ZERO
            self.tax.on_fill(day, iid, Side.SELL, q, dpx, fee)
            self.reflection.on_close(iid, day, self.tax.realized[-1][1])
            self._council_sized.discard(iid)
            self._post_mortem(iid, day, dpx, brief)
            self._close_plan(iid, day, px, reason, beyond)
            n += 1
        return n
