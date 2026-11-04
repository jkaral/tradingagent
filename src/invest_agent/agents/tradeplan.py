"""Trade plans, the reward-to-risk hard gate, plan exits, process scoring and calibration.

Every new entry must carry a complete TradePlan computed ONLY from bars available at the decision:

    entry   = the limit price the portfolio manager would pay
    stop    = below the recent 20-session low (minus a small ATR buffer), and at least 1 ATR below entry
    target  = the 60-session high if it is at least 1 ATR above entry (STRUCTURE target),
              otherwise entry + 3 ATR (EXTENSION target: the stock is already at its highs)
    reward_risk = (target - entry) / (entry - stop)
    quantity    = whole shares so that the loss at the stop, plus round-trip costs, is within the
                  owner's risk budget (default 1% of equity)
    p_target / p_stop / p_timeout = how often, in this instrument's own past (completed windows only),
                  a target and stop the same number of ATRs away were reached first within the
                  holding period. It is a base rate, not a forecast, and is checked by calibration.

The gate (``gate``) rejects a plan with: no stop or an incomplete plan; reward-to-risk below the minimum;
dollar risk above the budget (or a budget too small for one share); earnings known before the planned
exit; a single stock with no known earnings date; too little trading volume, or an order too large
for it. These rules are the owner's and no agent can override them.

Exits (``exit_check``) are simulated against each session's bar: a gap below the stop exits at the
open and is logged as LOSS_BEYOND_PLAN; otherwise the stop, then the target, then the time stop.
When the stop and target are both inside one bar, the stop is assumed to come first (conservative).
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from .signals import Bar, EventCalendar


@dataclass(frozen=True)
class PlanRules:
    min_reward_risk: float = 2.0
    max_risk_fraction: Decimal = Decimal("0.01")
    max_hold_sessions: int = 20
    atr_period: int = 14
    stop_lookback: int = 20
    target_lookback: int = 60
    min_stop_atr: float = 1.0
    stop_buffer_atr: float = 0.25
    extension_target_atr: float = 3.0
    min_avg_dollar_volume: float = 1_000_000.0  # 20-session average, CAD
    max_participation: float = 0.01  # order notional <= 1% of average daily dollar volume
    base_rate_lookback: int = 750  # sessions of history used for p_target
    single_stocks: frozenset[str] = frozenset()  # need a known earnings date to be tradable
    # A plan whose own estimate says it loses on average is not taken. None turns the check off.
    min_expected_r: float | None = 0.0
    # STRUCTURE: 60-session high (or an ATR extension at highs). ATR: target = entry + target_atr * ATR.
    target_mode: str = "STRUCTURE"
    target_atr: float = 3.0
    # Learned calibration: ((lo, hi, calibrated_p), ...) mapping the base-rate p_target to the hit
    # rate actually observed. Empty = use base rates as they are. Built by paper.learning.Calibrator.
    calibration: tuple[tuple[float, float, float], ...] = ()

    def calibrated(self, p: float) -> float:
        for lo, hi, c in self.calibration:
            if lo <= p < hi:
                return c
        return p


@dataclass
class TradePlan:
    instrument_id: str
    decided_on: str
    data_through: str  # last bar the plan used
    entry: float
    stop: float
    target: float
    target_kind: str
    reward_risk: float
    risk_per_share: float
    quantity: int
    dollar_risk: float
    risk_fraction: float
    p_target: float
    p_stop: float
    p_timeout: float
    expected_r: float
    base_rate_samples: int
    planned_exit_by: str
    atr: float
    avg_dollar_volume: float
    order_participation: float

    @property
    def complete(self) -> bool:
        vals = asdict(self).values()
        return all(v is not None and not (isinstance(v, float) and math.isnan(v)) for v in vals) and \
            self.stop < self.entry < self.target and self.quantity > 0

    def as_dict(self) -> dict:
        return {k: (round(v, 6) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def atr_series(bars: list[Bar], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(bars)
    trs: list[float] = []
    for i, b in enumerate(bars):
        hi = b.high if b.high is not None else max(b.open, b.close)
        lo = b.low if b.low is not None else min(b.open, b.close)
        tr = hi - lo if i == 0 else max(hi - lo, abs(hi - bars[i - 1].close), abs(lo - bars[i - 1].close))
        trs.append(tr)
        if i + 1 >= n:
            out[i] = sum(trs[i + 1 - n:i + 1]) / n
    return out


def _hi(b: Bar) -> float:
    return b.high if b.high is not None else max(b.open, b.close)


def _lo(b: Bar) -> float:
    return b.low if b.low is not None else min(b.open, b.close)


def base_rates(bars: list[Bar], atrs: list[float | None], stop_atr: float, target_atr: float, horizon: int,
               lookback: int) -> tuple[float, float, float, float, int]:
    """First passage in the instrument's own past, using ONLY windows that finished by the last bar.
    Returns p_target, p_stop, p_timeout, mean R of timeouts, samples."""
    last = len(bars) - 1
    start = max(0, last - lookback)
    hits = stops = touts = 0
    tout_r = 0.0
    for j in range(start, last - horizon + 1):  # j + horizon <= last: the window is complete
        a = atrs[j]
        if not a:
            continue
        e = bars[j].close
        s, t = e - stop_atr * a, e + target_atr * a
        outcome = None
        for k in range(j + 1, j + horizon + 1):
            if _lo(bars[k]) <= s:
                outcome = "S"
                break
            if _hi(bars[k]) >= t:
                outcome = "T"
                break
        if outcome == "T":
            hits += 1
        elif outcome == "S":
            stops += 1
        else:
            touts += 1
            tout_r += (bars[j + horizon].close - e) / (stop_atr * a)
    n = hits + stops + touts
    if n == 0:
        return 0.0, 0.0, 0.0, 0.0, 0
    return hits / n, stops / n, touts / n, (tout_r / touts if touts else 0.0), n


def build_plan(iid: str, bars: list[Bar], entry: Decimal, equity: Decimal, cash_cap: Decimal, cost_per_side: float,
               rules: PlanRules, decided_on: date) -> TradePlan | None:
    """``bars`` must be the point-in-time history visible at the decision (caller guarantees it)."""
    need = max(rules.atr_period, rules.stop_lookback, rules.target_lookback) + 1
    if len(bars) < need:
        return None
    atrs = atr_series(bars, rules.atr_period)
    atr = atrs[-1]
    if not atr:
        return None
    e = float(entry)
    low20 = min(_lo(b) for b in bars[-rules.stop_lookback:])
    stop = min(e - rules.min_stop_atr * atr, low20 - rules.stop_buffer_atr * atr)
    hi60 = max(_hi(b) for b in bars[-rules.target_lookback:])
    if rules.target_mode == "ATR":
        target, kind = e + rules.target_atr * atr, "ATR"
    elif hi60 >= e + atr:
        target, kind = hi60, "STRUCTURE"
    else:
        target, kind = e + rules.extension_target_atr * atr, "EXTENSION"
    rps = e - stop
    rr = (target - e) / rps if rps > 0 else 0.0
    per_share_loss = rps + e * 2 * cost_per_side
    budget = float(equity * rules.max_risk_fraction)
    qty = int(min(budget // per_share_loss if per_share_loss > 0 else 0, float(cash_cap) // e if e > 0 else 0))
    pt, ps, pto, tr, n = base_rates(bars, atrs, rps / atr, (target - e) / atr, rules.max_hold_sessions,
                                    rules.base_rate_lookback)
    if rules.calibration:  # learned correction: what fell short of target counts as a stop (conservative)
        pc = rules.calibrated(pt)
        ps, pt = min(1.0, ps + max(pt - pc, 0.0)), pc
    exp_r = pt * rr - ps + pto * tr
    vols = [b.volume * b.close for b in bars[-20:] if b.volume is not None]
    adv = sum(vols) / len(vols) if vols else 0.0
    exit_by = decided_on + timedelta(days=math.ceil(rules.max_hold_sessions * 7 / 5) + 4)
    return TradePlan(iid, str(decided_on), str(bars[-1].day), e, stop, target, kind, rr, rps, qty,
                     qty * per_share_loss, (qty * per_share_loss / float(equity)) if equity else 0.0,
                     pt, ps, pto, exp_r, n, str(exit_by), atr, adv, (qty * e / adv) if adv else math.inf)


def gate(plan: TradePlan | None, rules: PlanRules, calendar: EventCalendar, as_of: datetime, equity: Decimal) -> list[str]:
    """Reasons to reject; empty means the plan passes. Owner rules, not agent opinions."""
    if plan is None:
        return ["NO_PLAN: not enough history to set a stop and target"]
    r = []
    if not (plan.stop < plan.entry):
        r.append("NO_STOP")
    if plan.quantity <= 0:
        r.append(f"RISK_BUDGET_TOO_SMALL: {rules.max_risk_fraction:.0%} of equity cannot cover one share's stop risk")
    elif not plan.complete:
        r.append("INCOMPLETE_PLAN")
    if plan.reward_risk < rules.min_reward_risk:
        r.append(f"REWARD_RISK_BELOW_MIN: {plan.reward_risk:.2f} < {rules.min_reward_risk}")
    if rules.min_expected_r is not None and plan.expected_r <= rules.min_expected_r:
        r.append(f"NEGATIVE_EXPECTANCY: plan's own estimate {plan.expected_r:+.2f}R <= {rules.min_expected_r:+.2f}R")
    if plan.dollar_risk > float(equity * rules.max_risk_fraction) + 1e-9:
        r.append(f"RISK_ABOVE_MAX: {plan.dollar_risk:.2f} > {float(equity * rules.max_risk_fraction):.2f}")
    d0, d1 = date.fromisoformat(plan.decided_on), date.fromisoformat(plan.planned_exit_by)
    known = calendar.known_as_of(as_of)
    if any(e.kind == "EARNINGS" and e.instrument_id == plan.instrument_id and d0 < e.day <= d1 for e in known):
        r.append("EARNINGS_BEFORE_PLANNED_EXIT")
    if plan.instrument_id in rules.single_stocks and not any(
            e.kind == "EARNINGS" and e.instrument_id == plan.instrument_id and e.day > d0 for e in known):
        r.append("EARNINGS_DATE_UNKNOWN: single stock without a known next earnings date")
    if plan.avg_dollar_volume < rules.min_avg_dollar_volume:
        r.append(f"LOW_LIQUIDITY: avg dollar volume {plan.avg_dollar_volume:,.0f}")
    elif plan.order_participation > rules.max_participation:
        r.append(f"ORDER_TOO_LARGE_FOR_VOLUME: {plan.order_participation:.2%} of daily volume")
    return r


@dataclass
class OpenPlan:
    plan: TradePlan
    entry_day: date
    fill_price: float
    quantity: int
    sessions: int = 0


@dataclass
class PlanOutcome:
    instrument_id: str
    entry_day: str
    exit_day: str
    reason: str  # TARGET, STOP, LOSS_BEYOND_PLAN, TIME_STOP, RULE_EXIT, OPEN_AT_END
    fill_price: float
    exit_price: float
    quantity: int
    planned_r_at_target: float
    realized_r: float
    p_target: float
    hit_target: bool
    beyond_plan: bool
    plan: dict = field(default_factory=dict)


def exit_check(op: OpenPlan, bar: Bar, slip: float, max_hold: int) -> tuple[str, float, bool] | None:
    """(reason, exit price, beyond_plan) if the plan exits during ``bar``; None to keep holding."""
    p = op.plan
    if bar.day > op.entry_day and bar.open <= p.stop:
        return "LOSS_BEYOND_PLAN", bar.open * (1 - slip), True  # gapped through the stop
    if _lo(bar) <= p.stop:
        return "STOP", p.stop * (1 - slip), False
    if bar.day > op.entry_day and bar.open >= p.target:
        return "TARGET", bar.open * (1 - slip), False
    if _hi(bar) >= p.target:
        return "TARGET", p.target * (1 - slip), False
    if op.sessions >= max_hold:
        return "TIME_STOP", bar.close * (1 - slip), False
    return None


def realized_r(op: OpenPlan, exit_price: float) -> float:
    risk = op.fill_price - op.plan.stop
    return (exit_price - op.fill_price) / risk if risk > 0 else 0.0


# ---------------------------------------------------------------------------
# Scoring: process (was the decision made properly?) separately from outcome (did it make money?)
# ---------------------------------------------------------------------------

PROCESS_CHECKS = ("plan_complete", "reward_risk_ok", "risk_within_budget", "stop_honoured", "data_point_in_time",
                  "size_matches_plan")


def process_score(o: PlanOutcome, rules: PlanRules, guard_violations: int, slip: float) -> dict[str, bool]:
    p = o.plan
    stop = p.get("stop", 0.0)
    stop_ok = True
    if o.reason == "STOP":
        stop_ok = abs(o.exit_price - stop * (1 - slip)) < 1e-6 * max(stop, 1)
    elif o.reason in ("TARGET", "TIME_STOP", "RULE_EXIT", "OPEN_AT_END"):
        stop_ok = o.exit_price >= stop * (1 - slip) - 1e-9 or o.reason == "RULE_EXIT"
    return {
        "plan_complete": bool(p) and p.get("stop", 0) < p.get("entry", 0) < p.get("target", 0),
        "reward_risk_ok": p.get("reward_risk", 0) >= rules.min_reward_risk,
        "risk_within_budget": p.get("risk_fraction", 1) <= float(rules.max_risk_fraction) + 1e-9,
        "stop_honoured": stop_ok,  # a gap through the stop is honoured (exit at the open) but logged beyond plan
        "data_point_in_time": guard_violations == 0 and p.get("data_through", "9999") <= p.get("decided_on", ""),
        "size_matches_plan": 0 < o.quantity <= p.get("quantity", 0),
    }


def calibration(outcomes: list[PlanOutcome], buckets=(0.0, 0.2, 0.3, 0.4, 0.5, 1.01)) -> dict:
    """Predicted p_target vs how often the target was actually hit (completed plans only)."""
    done = [o for o in outcomes if o.reason not in ("OPEN_AT_END", "RULE_EXIT")]
    rows = []
    for lo, hi in zip(buckets, buckets[1:]):
        xs = [o for o in done if lo <= o.p_target < hi]
        if xs:
            rows.append({"bucket": f"{lo:.0%}-{min(hi, 1):.0%}", "n": len(xs),
                         "predicted": sum(o.p_target for o in xs) / len(xs),
                         "actual": sum(o.hit_target for o in xs) / len(xs)})
    brier = (sum((o.p_target - o.hit_target) ** 2 for o in done) / len(done)) if done else None
    return {"n": len(done), "brier": brier, "buckets": rows,
            "enough": len(done) >= 100,
            "note": "needs 100+ completed plans before the estimates can be called honest or not"}


def trade_metrics(outcomes: list[PlanOutcome]) -> dict:
    closed = [o for o in outcomes if o.reason != "OPEN_AT_END"]
    rs = [o.realized_r for o in closed]
    wins, losses = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    pnl = [(o.exit_price - o.fill_price) * o.quantity for o in closed]
    gp, gl = sum(x for x in pnl if x > 0), -sum(x for x in pnl if x <= 0)
    by = {}
    for o in outcomes:
        by[o.reason] = by.get(o.reason, 0) + 1
    return {"closed": len(closed), "open_at_end": len(outcomes) - len(closed),
            "win_rate": len(wins) / len(rs) if rs else None,
            "expectancy_r": sum(rs) / len(rs) if rs else None,
            "avg_win_r": sum(wins) / len(wins) if wins else None,
            "avg_loss_r": sum(losses) / len(losses) if losses else None,
            "profit_factor": (gp / gl) if gl > 0 else (math.inf if gp > 0 else None),
            "avg_planned_rr": sum(o.planned_r_at_target for o in outcomes) / len(outcomes) if outcomes else None,
            "losses_beyond_plan": sum(o.beyond_plan for o in outcomes),
            "worst_r": min(rs) if rs else None, "exits_by_reason": by}


class Planner:
    """Builds and gates plans at decision time. Reads the price book only through ``bars_as_of(as_of)``,
    so it sits under the same decision-clock guard as research and the strategy builder."""

    def __init__(self, prices, calendar: EventCalendar, rules: PlanRules, cost_per_side: float,
                 extra_cost: dict[str, float] | None = None,
                 calibration_history: list[tuple[date, tuple]] | None = None):
        self.prices, self.calendar, self.rules, self.cost = prices, calendar, rules, cost_per_side
        self.extra_cost = extra_cost or {}  # e.g. FX conversion fee per side, so dollar risk includes it
        # Point-in-time learning: (learned_on, table). A decision uses only a table learned BEFORE it.
        self.calibration_history = sorted(calibration_history or [], key=lambda x: x[0])

    def rules_for(self, decided_on: date) -> PlanRules:
        table = None
        for learned_on, t in self.calibration_history:
            if learned_on < decided_on:
                table = t
        if table is None:
            return self.rules
        from dataclasses import replace
        return replace(self.rules, calibration=tuple(tuple(x) for x in table))

    def plan(self, as_of: datetime, iid: str, entry: Decimal, equity: Decimal, cash_cap: Decimal,
             decided_on: date) -> tuple[TradePlan | None, list[str]]:
        from .signals import bars_as_of

        rules = self.rules_for(decided_on)
        p = build_plan(iid, bars_as_of(self.prices, iid, as_of), entry, equity, cash_cap,
                       self.cost + self.extra_cost.get(iid, 0.0), rules, decided_on)
        return p, gate(p, rules, self.calendar, as_of, equity)
