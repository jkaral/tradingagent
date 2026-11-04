"""Paper simulation on REAL daily data, with proofs that no decision used later data.

Data: raw (not dividend-adjusted) daily bars saved from Yahoo's chart endpoint, plus Bank of Canada
USD/CAD. Downloads are untrusted input: only numeric fields are read, and every bar is validated by
the MarketObservation schema.

Timing (same convention as signals.py):
* a session's close is observed at 16:00 Toronto time and AVAILABLE at 18:00;
* decisions run at 18:30, after that close; fills happen at the next session's open;
* USD bars are converted to CAD: the close at that day's Bank of Canada rate (published ~16:30, so
  known before the 18:30 decision), the open at the PREVIOUS day's rate (known before the open).

Leakage proofs (``prove_no_lookahead``):
1. Clock guard: during every decision (research brief + strategy signals) the price book refuses any
   query later than the decision time. One violation raises ``LookAheadError``.
2. Truncation: re-run with every bar after day c deleted. All decisions up to c must be identical.
3. Scrambled future: re-run with every bar after c replaced by random prices, plus fabricated extra
   sessions. All decisions up to c must be identical.
A snapshot hash of the input data up to the cutoff is recorded so the run can be reproduced.

Paper only. Results on a few months of real data are not evidence of future profit.
"""

from __future__ import annotations

import contextvars
import dataclasses
import hashlib
import json
import random
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from ..costs import CostModel
from ..marketdata import PriceBook
from ..schemas import AccountType, MarketObservation
from ..tax_reserve import TaxProfile
from .council import Council, NeutralChair
from .demo import CHAMPION_PARAMS, World
from .edge import EdgeConfig
from .signals import TOR, EventCalendar
from .tradeplan import PlanRules, Planner
from .team import (DataResearchAgent, Orchestrator, PortfolioManagerAgent, RiskComplianceAgent, RiskLimits,
                   SimResult, StrategyBuilderAgent, TaxManagerAgent)

PROVIDER = "yahoo-chart-raw"


class LookAheadError(AssertionError):
    pass


# ---------------------------------------------------------------------------
# Clock-guarded price book
# ---------------------------------------------------------------------------

_decision_clock: contextvars.ContextVar[datetime | None] = contextvars.ContextVar("decision_clock", default=None)


class GuardedPriceBook(PriceBook):
    """A PriceBook that, while a decision is running, rejects queries past the decision time.
    The execution simulator (fills at the next open) runs outside the guard, as it should."""

    violations: list[str]

    def __init__(self, *a, **kw):
        self.violations = []
        super().__init__(*a, **kw)

    def _check(self, what: str, as_of: datetime) -> None:
        clock = _decision_clock.get()
        if clock is not None and as_of > clock:
            msg = f"{what} queried as of {as_of.isoformat()} during a decision at {clock.isoformat()}"
            self.violations.append(msg)
            raise LookAheadError(msg)

    def history(self, instrument_id, as_of):
        self._check(f"history({instrument_id})", as_of)
        return super().history(instrument_id, as_of)

    def latest(self, instrument_id, as_of):
        self._check(f"latest({instrument_id})", as_of)
        return super().latest(instrument_id, as_of)

    def latest_fx(self, base, quote, as_of):
        self._check(f"fx({base}{quote})", as_of)
        return super().latest_fx(base, quote, as_of)


def _guard(fn):
    def wrapped(as_of, *a, **kw):
        token = _decision_clock.set(as_of)
        try:
            return fn(as_of, *a, **kw)
        finally:
            _decision_clock.reset(token)
    return wrapped


# ---------------------------------------------------------------------------
# Loading real data
# ---------------------------------------------------------------------------


@dataclass
class Bars:
    symbol: str
    currency: str
    days: list[date]
    open: list[float]
    high: list[float]
    low: list[float]
    close: list[float]
    volume: list[float]


def read_yahoo(path: Path) -> Bars:
    r = json.loads(path.read_text(encoding="utf-8"))["chart"]["result"][0]
    m, q = r["meta"], r["indicators"]["quote"][0]
    tz = TOR  # all listed venues here keep Toronto/New York hours
    out = Bars(str(m["symbol"]), str(m["currency"]), [], [], [], [], [], [])
    for i, t in enumerate(r["timestamp"]):
        vals = [q[k][i] for k in ("open", "high", "low", "close")]
        if any(v is None or not isinstance(v, (int, float)) or v <= 0 for v in vals):
            continue  # skip incomplete bars rather than guess
        out.days.append(datetime.fromtimestamp(int(t), tz).date())
        for k, v in zip(("open", "high", "low", "close"), vals):
            getattr(out, k).append(float(v))
        out.volume.append(float(q["volume"][i] or 0))
    return out


def read_boc_fx(path: Path) -> dict[date, Decimal]:
    j = json.loads(path.read_text(encoding="utf-8"))
    return {date.fromisoformat(o["d"]): Decimal(str(o["FXUSDCAD"]["v"])) for o in j["observations"]
            if o.get("FXUSDCAD", {}).get("v")}


def _rate_on_or_before(fx: dict[date, Decimal], d: date, strictly_before: bool = False) -> Decimal | None:
    for k in range(0, 10):
        x = d - timedelta(days=k + (1 if strictly_before else 0))
        if x in fx:
            return fx[x]
    return None


def _q(x: Decimal | float) -> Decimal:
    return Decimal(str(x)).quantize(Decimal("0.0001"))


def to_observations(bars: Bars, fx: dict[date, Decimal], *, cutoff: date) -> list[MarketObservation]:
    """Raw bars -> CAD MarketObservations up to and including ``cutoff``."""
    ingested = datetime.now(UTC)
    iid = bars.symbol
    out = []
    for i, d in enumerate(bars.days):
        if d > cutoff:
            break
        if bars.currency == "CAD":
            r_close = r_open = Decimal(1)
            flags: tuple[str, ...] = ("REAL",)
        else:
            r_close = _rate_on_or_before(fx, d)
            r_open = _rate_on_or_before(fx, d, strictly_before=True)
            if r_close is None or r_open is None:
                continue
            flags = ("REAL", "USD_CONVERTED_BOC")
        o, h, l, c = (_q(Decimal(str(bars.open[i])) * r_open), _q(Decimal(str(bars.high[i])) * r_close),
                      _q(Decimal(str(bars.low[i])) * r_close), _q(Decimal(str(bars.close[i])) * r_close))
        h, l = max(h, o, c), min(l, o, c)
        close_local = datetime.combine(d, time(16), TOR)
        out.append(MarketObservation(
            instrument_id=iid, observed_at=close_local.astimezone(UTC),
            available_at=(close_local + timedelta(hours=2)).astimezone(UTC), ingested_at=ingested,
            provider=PROVIDER, dataset_version=f"raw-to-{cutoff}", currency="CAD", open=o, high=h, low=l, close=c,
            volume=Decimal(int(bars.volume[i])), quality_flags=flags))
    return out


@dataclass
class RealWorld(World):
    dividends: dict = field(default_factory=dict)  # instrument -> ex-date -> CAD per share
    currencies: dict = field(default_factory=dict)  # instrument -> listing currency
    fx: dict = field(default_factory=dict)  # date -> USD/CAD (Bank of Canada)


def read_yahoo_dividends(path: Path) -> dict[date, float]:
    r = json.loads(path.read_text(encoding="utf-8"))["chart"]["result"][0]
    out = {}
    for v in (r.get("events") or {}).get("dividends", {}).values():
        amt = v.get("amount")
        if isinstance(amt, (int, float)) and amt > 0:
            out[datetime.fromtimestamp(int(v["date"]), TOR).date()] = float(amt)
    return out


def load_world(raw_dir: Path, symbols: list[str], *, cutoff: date, benchmark: str = "VFV.TO") -> tuple[RealWorld, list[date]]:
    """Benchmark = total return (dividends reinvested on the ex-date) of ``benchmark``, in CAD."""
    fx = read_boc_fx(raw_dir / "FXUSDCAD.json")
    obs, days = [], set()
    bench, divs, ccy = {}, {}, {}
    for s in symbols:
        b = read_yahoo(raw_dir / f"{s}.json")
        o = to_observations(b, fx, cutoff=cutoff)
        obs += o
        ccy[s] = b.currency
        days |= {d for d in b.days if d <= cutoff}
        dv = {}
        for d, amt in read_yahoo_dividends(raw_dir / f"{s}.json").items():
            if d > cutoff:
                continue
            rate = Decimal(1) if b.currency == "CAD" else _rate_on_or_before(fx, d)
            if rate is not None:
                dv[d] = _q(Decimal(str(amt)) * rate)
        divs[s] = dv
        if s == benchmark:
            idx, prev = None, None
            for x in o:
                d = x.observed_at.astimezone(TOR).date()
                idx = x.close if idx is None else idx * (x.close + dv.get(d, Decimal(0))) / prev
                prev = x.close
                bench[d] = idx
    return RealWorld(GuardedPriceBook(obs), EventCalendar([]), list(symbols), bench, divs, ccy, fx), sorted(days)


def snapshot_hash(world: World, cutoff: date) -> str:
    h = hashlib.sha256()
    for iid in world.ids:
        for o in world.prices.history(iid, datetime.combine(cutoff, time(23, 59), TOR)):
            h.update(o.content_hash.encode())
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------


class OpenGateBuilder(StrategyBuilderAgent):
    """DIAGNOSTIC ONLY: every rule's signal is sent on as if it had passed the profit detector, so the
    council, risk and portfolio manager can be observed on real signals. Never for paper or live use."""

    def signals(self, as_of, held):
        return [type(s)(s.strategy, s.instrument_id, s.exposure, "LIVE_PAPER") for s in super().signals(as_of, held)]


def single_stocks(raw_dir: Path, symbols: list[str]) -> frozenset[str]:
    """Instruments Yahoo labels EQUITY (single companies, which report earnings); ETFs are excluded."""
    out = set()
    for s in symbols:
        meta = json.loads((raw_dir / f"{s}.json").read_text(encoding="utf-8"))["chart"]["result"][0]["meta"]
        if meta.get("instrumentType") == "EQUITY":
            out.add(s)
    return frozenset(out)


def run(world: World, days: list[date], *, capital: Decimal, profile: dict | None = None,
        params: dict | None = None, council: bool = True, open_gate: bool = False,
        plan_rules: PlanRules | None = None, rules: list[str] | None = None,
        fx_fee_bps: Decimal | None = None, credit_dividends: bool = True,
        calibration_history: list | None = None) -> SimResult:
    """``days`` are real sessions; the last one only serves as the 'next session' for the one before it.
    ``fx_fee_bps``: conversion fee per side on USD-listed instruments (CAD account). Default is the
    CostModel ASSUMPTION (150 bps); 0 means a USD cash balance is held. Dividends are credited when the
    world has them (RealWorld)."""
    from .signals import STRATEGIES

    p = CHAMPION_PARAMS | (params or {})
    prof = profile or {}
    cal = EventCalendar(world.calendar.events, earnings_window_days=int(p["research.earnings_window_days"]))
    costs = CostModel(fx_cost_bps=Decimal("0"))  # FX is charged below as a per-instrument fee, not in the edge test
    fx_bps = CostModel().fx_cost_bps if fx_fee_bps is None else fx_fee_bps
    ccy = getattr(world, "currencies", {})
    fee_rate = {i: fx_bps / Decimal(10000) for i, c in ccy.items() if c != "CAD"}
    strat = {k: STRATEGIES[k] for k in rules} if rules else None
    limits = RiskLimits(account_type=AccountType.NON_REGISTERED, daily_loss_limit=prof.get("daily_loss_limit"),
                        daily_loss_fraction=prof.get("daily_loss_fraction"),
                        monthly_loss_fraction=prof.get("monthly_loss_fraction"),
                        max_position_fraction=Decimal(str(p["risk.max_position_fraction"])))
    research = DataResearchAgent(world.prices, cal, world.ids, max_stale_hours=float(p["research.max_stale_hours"]))
    builder = (OpenGateBuilder if open_gate else StrategyBuilderAgent)(world.prices, cal, world.ids, costs,
                                                                         rules=strat, edge_cfg=EdgeConfig())
    research.brief = _guard(research.brief)
    builder.signals = _guard(builder.signals)
    planner = None
    if plan_rules is not None:
        planner = Planner(world.prices, cal, plan_rules, float((costs.assumed_half_spread_bps + costs.slippage_bps)
                                                                / Decimal(10000)), {k: float(v) for k, v in fee_rate.items()},
                          calibration_history)
        planner.plan = _guard(planner.plan)
    orch = Orchestrator(
        research, builder, RiskComplianceAgent(limits),
        PortfolioManagerAgent(limits.max_position_fraction, Decimal(str(p["pm.limit_tolerance_bps"]))),
        TaxManagerAgent(TaxProfile(year=2026, province=prof.get("province"),
                                   other_income_estimate=prof.get("other_income_estimate", Decimal("5000")),
                                   provincial_marginal_rate=prof.get("provincial_marginal_rate", Decimal("0.0505")),
                                   floor_rate=Decimal("0.25"))),
        world.prices, costs, capital,
        council=Council(chair=NeutralChair(approve_margin=float(p["council.approve_margin"]))) if council else None,
        planner=planner, dividends=getattr(world, "dividends", None) if credit_dividends else None,
        fee_rate=fee_rate)
    return orch.run(days, verbose_days=len(days))  # log every day, so the replay shows every decision


def window(all_days: list[date], start: date, end: date) -> list[date]:
    """Sessions from ``start`` to ``end`` plus one extra 'next session' marker (end + 1 weekday)."""
    ds = [d for d in all_days if start <= d <= end]
    nxt = end + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return ds + [nxt]


# ---------------------------------------------------------------------------
# Leakage proofs
# ---------------------------------------------------------------------------


def _future_variant(world: World, cut: date, mode: str, seed: int) -> World:
    """Copy of ``world`` whose bars after ``cut`` are deleted ('truncate') or randomised ('scramble')."""
    rng = random.Random(seed)
    far = datetime(2100, 1, 1, tzinfo=UTC)
    obs = []
    for iid in world.ids:
        for o in world.prices.history(iid, far):
            if o.observed_at.astimezone(TOR).date() <= cut:
                obs.append(o)
            elif mode == "scramble":
                k = Decimal(str(round(rng.uniform(0.5, 2.0), 4)))
                o2, c2 = _q(o.open * k), _q(o.close * Decimal(str(round(rng.uniform(0.5, 2.0), 4))))
                obs.append(o.model_copy(update={"open": o2, "close": c2, "high": max(o2, c2) * 2, "low": min(o2, c2) / 2,
                                                "quality_flags": ("SCRAMBLED_FUTURE",)}))
        if mode == "scramble":  # fabricated extra future sessions with an absurd rally
            last = world.prices.history(iid, far)[-1]
            for j in range(1, 6):
                d = cut + timedelta(days=30 + j)
                cl = datetime.combine(d, time(16), TOR)
                px = _q(last.close * 3)
                obs.append(last.model_copy(update={"observed_at": cl.astimezone(UTC),
                                                   "available_at": (cl + timedelta(hours=2)).astimezone(UTC),
                                                   "open": px, "close": px, "high": px, "low": px,
                                                   "quality_flags": ("FABRICATED_FUTURE",)}))
    return dataclasses.replace(world, prices=GuardedPriceBook(obs))


def _decisions_up_to(r: SimResult, cut: date) -> list[str]:
    return [json.dumps(m, sort_keys=True, default=str) for m in r.log if m["day"] <= str(cut)]


@dataclass
class ProofResult:
    cut: date
    mode: str
    decisions_compared: int
    identical: bool
    equity_identical: bool
    guard_violations: int
    first_difference: str = ""


def prove_no_lookahead(world: World, days: list[date], cuts: list[date], *, capital: Decimal,
                       profile: dict | None = None, seed: int = 2026, open_gate: bool = False,
                       plan_rules: PlanRules | None = None) -> list[ProofResult]:
    out = []
    for i, cut in enumerate(cuts):
        later = [d for d in days if d > cut]
        ds = [d for d in days if d <= cut] + (later[:1] or [cut + timedelta(days=1)])
        base = run(world, ds, capital=capital, profile=profile, open_gate=open_gate, plan_rules=plan_rules)
        ref = _decisions_up_to(base, cut)
        ref_eq = [(d, v) for d, v in base.equity_curve if d <= cut]
        for mode in ("truncate", "scramble"):
            w2 = _future_variant(world, cut, mode, seed + i)
            r2 = run(w2, ds, capital=capital, profile=profile, open_gate=open_gate, plan_rules=plan_rules)
            got = _decisions_up_to(r2, cut)
            diff = next((f"{a[:160]} != {b[:160]}" for a, b in zip(ref, got) if a != b), "")
            if not diff and len(ref) != len(got):
                diff = f"{len(ref)} vs {len(got)} messages"
            out.append(ProofResult(cut, mode, len(ref), ref == got,
                                   ref_eq == [(d, v) for d, v in r2.equity_curve if d <= cut],
                                   len(w2.prices.violations), diff))
    return out
