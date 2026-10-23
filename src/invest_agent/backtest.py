"""Event-driven daily backtest of allocation-maintenance strategies.

Timing model (point-in-time)
* Decisions are made at 09:00 America/Toronto on scheduled review days using a
  PriceBook query ``as_of`` that time; only data whose ``available_at`` is
  earlier is visible (prior day's close, published after the close).
* Orders are day limit orders executed against that day's bar:
  - execution price = open adjusted by half-spread + slippage (adverse);
  - a buy fills only if that price <= limit, a sell only if >= limit
    (an intraday high/low crossing the limit is NOT treated as a fill);
  - fill quantity is capped at ``max_participation`` of the day's volume,
    rounded down to the instrument increment; the remainder expires unfilled.
* Sale proceeds become available after ``settlement_days`` trading days.
* External contributions arrive on the first trading day of each month.
* Corporate actions (splits, cash distributions) apply at the start of their
  ex-date; prices are RAW (unadjusted).

Limitations: synthetic or user-supplied data only; survivorship bias is not
addressed unless the dataset includes delisted instruments; tax is not modelled.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

from .costs import BPS, CostModel
from .lots import OperationalLot, consume
from .marketdata import PriceBook
from .money import ONE, ZERO, round_down_to_increment, round_money
from .performance import annualised_return, annualised_vol, max_drawdown, twr_index, xirr
from .portfolio import Holding, PortfolioState, value_portfolio
from .schemas import Instrument, InvestmentPolicy, MarketObservation, Side
from .strategy import plan

TORONTO = ZoneInfo("America/Toronto")


@dataclass(frozen=True)
class CorporateAction:
    instrument_id: str
    ex_date: date
    kind: str  # SPLIT (ratio = new units per old unit) or CASH_DIST (amount per unit, instrument ccy)
    value: Decimal


@dataclass(frozen=True)
class BacktestConfig:
    start: date
    end: date
    initial_cash: Decimal
    monthly_contribution: Decimal = ZERO
    settlement_days: int = 1
    max_participation: Decimal = Decimal("0.05")
    base_currency: str = "CAD"


@dataclass
class BacktestResult:
    name: str
    dates: list[date]
    values: list[Decimal]
    flows: list[Decimal]
    trades: int = 0
    unfilled_or_partial: int = 0
    gross_traded: Decimal = ZERO
    costs: Decimal = ZERO
    cash_weights: list[float] = field(default_factory=list)
    max_weight_seen: float = 0.0
    constraint_breaches: int = 0
    notes: list[str] = field(default_factory=list)

    def metrics(self) -> dict:
        idx = twr_index(self.values, self.flows)
        years = max((self.dates[-1] - self.dates[0]).days / 365.25, 1e-9)
        cfs = [(self.dates[0], -float(self.values[0]))]
        cfs += [(d, -float(f)) for d, f in zip(self.dates[1:], self.flows[1:]) if f]
        cfs.append((self.dates[-1], float(self.values[-1])))
        mean_v = float(sum(self.values, ZERO)) / len(self.values)
        return {
            "strategy": self.name,
            "end_value": str(round_money(self.values[-1], "CAD")),
            "twr_annualised": annualised_return(idx, years),
            "mwr_annualised": xirr(cfs),
            "max_drawdown_twr": max_drawdown(idx),
            "volatility_annualised": annualised_vol(idx),
            "trades": self.trades,
            "unfilled_or_partial_orders": self.unfilled_or_partial,
            "turnover_annualised": float(self.gross_traded) / mean_v / years if mean_v else 0.0,
            "total_costs_cad": str(round_money(self.costs, "CAD")),
            "avg_cash_weight": sum(self.cash_weights) / len(self.cash_weights) if self.cash_weights else 0.0,
            "max_single_weight": self.max_weight_seen,
            "constraint_breach_days": self.constraint_breaches,
        }


class _Sim:
    def __init__(self, name, cfg: BacktestConfig, prices: PriceBook, instruments, costs: CostModel,
                 bars: dict[tuple[str, date], MarketObservation], actions: list[CorporateAction]):
        self.name, self.cfg, self.prices, self.instruments, self.costs = name, cfg, prices, instruments, costs
        self.bars, self.actions = bars, actions
        self.qty: dict[str, Decimal] = {}
        self.cash = cfg.initial_cash
        self.pending: list[tuple[int, Decimal]] = []  # (available_on_day_index, amount)
        self.lots: list[OperationalLot] = []
        self.res = BacktestResult(name, [], [], [])
        self._lot_n = 0
        self.held_aside = ZERO  # contributions a strategy chooses not to invest (buy-and-hold)

    def settle(self, i: int) -> None:
        keep = []
        for due, amt in self.pending:
            if due <= i:
                self.cash += amt
            else:
                keep.append((due, amt))
        self.pending = keep

    def apply_actions(self, d: date) -> None:
        for a in self.actions:
            if a.ex_date != d or self.qty.get(a.instrument_id, ZERO) == ZERO:
                continue
            if a.kind == "SPLIT":
                old = self.qty[a.instrument_id]
                self.qty[a.instrument_id] = old * a.value
                self.lots = [replace(l, quantity=l.quantity * a.value, remaining=l.remaining * a.value)
                             if l.instrument_id == a.instrument_id else l for l in self.lots]
            elif a.kind == "CASH_DIST":
                inst = self.instruments[a.instrument_id]
                fx = self.prices.fx_rate(inst.currency, self.cfg.base_currency,
                                         datetime.combine(d, time(23), TORONTO)) or ONE
                self.cash += self.qty[a.instrument_id] * a.value * fx

    def state(self, as_of: datetime) -> PortfolioState:
        return PortfolioState("bt", "bt", as_of, {k: Holding(k, v) for k, v in self.qty.items() if v},
                              {self.cfg.base_currency: self.cash},
                              reserved_cash={self.cfg.base_currency: self.held_aside})

    def execute(self, trades, d: date, i: int) -> None:
        for tr in trades:
            bar = self.bars.get((tr.instrument_id, d))
            inst: Instrument = self.instruments[tr.instrument_id]
            if bar is None or bar.open is None:
                self.res.unfilled_or_partial += 1
                continue
            adverse = (self.costs.assumed_half_spread_bps + self.costs.slippage_bps) / BPS
            px = bar.open * (ONE + adverse) if tr.side is Side.BUY else bar.open * (ONE - adverse)
            if (tr.side is Side.BUY and px > tr.limit_price) or (tr.side is Side.SELL and px < tr.limit_price):
                self.res.unfilled_or_partial += 1
                continue
            cap = round_down_to_increment((bar.volume or ZERO) * self.cfg.max_participation, inst.quantity_increment)
            q = min(tr.quantity, cap)
            if q < tr.quantity:
                self.res.unfilled_or_partial += 1
            if q <= ZERO:
                continue
            fx = self.prices.fx_rate(inst.currency, self.cfg.base_currency,
                                     datetime.combine(d, time(16), TORONTO)) or ONE
            notional_base = q * px * fx
            fee = self.costs.commission(inst.currency) * fx
            fxc = self.costs.fx_cost(notional_base, inst.currency, self.cfg.base_currency)
            spread_cost = q * bar.open * fx * adverse
            if tr.side is Side.BUY:
                need = notional_base + fee + fxc
                if need > self.cash:
                    self.res.notes.append(f"{d} insufficient cash for {tr.instrument_id}; skipped")
                    self.res.unfilled_or_partial += 1
                    continue
                self.cash -= need
                self.qty[tr.instrument_id] = self.qty.get(tr.instrument_id, ZERO) + q
                self._lot_n += 1
                self.lots.append(OperationalLot(f"L{self._lot_n}", tr.instrument_id, d, q, q))
            else:
                q = min(q, self.qty.get(tr.instrument_id, ZERO))
                if q <= ZERO:
                    continue
                self.qty[tr.instrument_id] -= q
                self.lots = consume(self.lots, tr.instrument_id, q)
                self.pending.append((i + self.cfg.settlement_days, notional_base - fee - fxc))
            self.res.trades += 1
            self.res.gross_traded += notional_base
            self.res.costs += fee + fxc + spread_cost

    def record(self, d: date, flow: Decimal, policy: InvestmentPolicy) -> None:
        as_of = datetime.combine(d, time(18, 30), TORONTO)
        st = PortfolioState("bt", "bt", as_of, {k: Holding(k, v) for k, v in self.qty.items() if v},
                            {self.cfg.base_currency: self.cash + sum((a for _, a in self.pending), ZERO)})
        val = value_portfolio(st, self.instruments, self.prices, self.cfg.base_currency, as_of)
        self.res.dates.append(d)
        self.res.values.append(val.total)
        self.res.flows.append(flow)
        if val.valid:
            self.res.cash_weights.append(float(val.cash_weight))
            if val.weights:
                self.res.max_weight_seen = max(self.res.max_weight_seen, float(max(val.weights.values())))
            breach = any(val.weights.get(k, ZERO) > v for k, v in policy.max_weight.items())
            self.res.constraint_breaches += int(breach or self.cash < ZERO)


def _month_starts(days: list[date]) -> set[int]:
    out, prev = set(), None
    for i, d in enumerate(days):
        if prev is None or (d.year, d.month) != (prev.year, prev.month):
            out.add(i)
        prev = d
    return out


def run(name: str, *, cfg: BacktestConfig, policy: InvestmentPolicy, instruments: dict[str, Instrument],
        observations: list[MarketObservation], prices: PriceBook, costs: CostModel,
        mode: str, rebalance_every_months: int = 12, actions: list[CorporateAction] = ()) -> BacktestResult:
    """mode: 'baseline' | 'buy_and_hold' | 'contributions_only' | 'calendar_rebalance'"""
    days = sorted({o.observed_at.astimezone(TORONTO).date() for o in observations
                   if cfg.start <= o.observed_at.astimezone(TORONTO).date() <= cfg.end})
    bars = {(o.instrument_id, o.observed_at.astimezone(TORONTO).date()): o for o in observations}
    sim = _Sim(name, cfg, prices, instruments, costs, bars, list(actions))
    month_starts = _month_starts(days)
    month_count = 0
    initial_invested = False
    hold_policy = policy.model_copy(update={"allow_rebalancing_sales": False})
    contributions_policy = policy.model_copy(update={"allow_rebalancing_sales": False})
    calendar_policy = policy.model_copy(update={"allow_rebalancing_sales": True, "rebalance_band_abs": ZERO,
                                                "rebalance_band_rel": None})
    for i, d in enumerate(days):
        sim.settle(i)
        sim.apply_actions(d)
        flow = ZERO
        if i in month_starts and i > 0 and cfg.monthly_contribution > ZERO:
            sim.cash += cfg.monthly_contribution
            flow = cfg.monthly_contribution
            if mode == "buy_and_hold":
                sim.held_aside += cfg.monthly_contribution  # contributions stay in cash
        decision_time = datetime.combine(d, time(9, 0), TORONTO)
        if i in month_starts:
            month_count += 1
            pol = None
            if mode == "baseline":
                pol = policy
            elif mode == "contributions_only":
                pol = contributions_policy
            elif mode == "calendar_rebalance":
                pol = calendar_policy if (month_count - 1) % rebalance_every_months == 0 else contributions_policy
            elif mode == "buy_and_hold" and not initial_invested:
                pol = hold_policy  # retried until the initial capital is deployed, then never trades
            if pol is not None:
                st = sim.state(decision_time)
                val = value_portfolio(st, instruments, prices, cfg.base_currency, decision_time)
                sr = plan(state=st, valuation=val, instruments=instruments, policy=pol, prices=prices,
                          lots=sim.lots, costs=costs, decision_time=decision_time)
                sim.execute(sr.trades, d, i)
                if mode == "buy_and_hold" and not sr.trades and not any(n.startswith("SKIP") for n in sr.notes):
                    initial_invested = True
        sim.record(d, flow, policy)
    return sim.res


def compare(*, cfg: BacktestConfig, policy: InvestmentPolicy, instruments, observations, prices, costs,
            actions=()) -> list[dict]:
    out = []
    for name, mode in [("baseline_band", "baseline"), ("buy_and_hold", "buy_and_hold"),
                       ("contributions_only", "contributions_only"), ("calendar_annual", "calendar_rebalance")]:
        r = run(name, cfg=cfg, policy=policy, instruments=instruments, observations=observations, prices=prices,
                costs=costs, mode=mode, actions=actions)
        out.append(r.metrics() | {"notes": r.notes[:5]})
    return out

