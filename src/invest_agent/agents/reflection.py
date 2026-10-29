"""Post-trade reflection: which council arguments preceded winning vs losing trades?

This is the safe version of "self-reflection". It measures and SUGGESTS; it never
changes weights, prompts or models by itself. Reasons:
* Small samples: a handful of trades says almost nothing (outcome bias). A suggestion
  is produced only with >= ``min_trades`` closed trades for an argument AND a win-rate
  gap that clears a simple binomial-noise band.
* Feedback loops that retrain on their own recent results overfit to noise and can
  drift without anyone noticing.
A suggestion becomes a change only if you approve it as a new, versioned parameter
set, which is then tested in shadow mode first.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass
class RoundTrip:
    instrument_id: str
    opened: date
    closed: date | None = None
    pnl: Decimal | None = None
    arguments: list[str] = field(default_factory=list)  # "member:stance:claim"


@dataclass
class ArgumentStats:
    argument: str
    trades: int
    wins: int
    avg_pnl: float

    @property
    def win_rate(self) -> float:
        return self.wins / self.trades if self.trades else 0.0


class ReflectionLog:
    def __init__(self, min_trades: int = 20):
        self.open: dict[str, RoundTrip] = {}
        self.closed: list[RoundTrip] = []
        self.min_trades = min_trades

    def on_open(self, iid: str, day: date, arguments: list[str]) -> None:
        self.open.setdefault(iid, RoundTrip(iid, day, arguments=list(arguments)))

    def on_close(self, iid: str, day: date, pnl: Decimal) -> None:
        rt = self.open.pop(iid, None)
        if rt is not None:
            rt.closed, rt.pnl = day, pnl
            self.closed.append(rt)

    def stats(self) -> list[ArgumentStats]:
        by: dict[str, list[Decimal]] = {}
        for rt in self.closed:
            for a in rt.arguments:
                by.setdefault(a, []).append(rt.pnl or Decimal(0))
        return [ArgumentStats(a, len(v), sum(1 for x in v if x > 0), float(sum(v)) / len(v)) for a, v in sorted(by.items())]

    def suggestions(self) -> list[str]:
        n_all = len(self.closed)
        if n_all < self.min_trades:
            return [f"only {n_all} closed trades: too few to learn from (need {self.min_trades}); no changes suggested"]
        base = sum(1 for rt in self.closed if (rt.pnl or 0) > 0) / n_all
        out = []
        for s in self.stats():
            if s.trades < self.min_trades:
                continue
            band = 2 * math.sqrt(base * (1 - base) / s.trades)  # ~95% noise band around the base win rate
            if s.win_rate < base - band:
                out.append(f"'{s.argument}' preceded losing trades more than chance ({s.win_rate:.0%} vs {base:.0%}, "
                           f"n={s.trades}): consider lowering its weight in a NEW parameter version; test in shadow")
            elif s.win_rate > base + band:
                out.append(f"'{s.argument}' preceded winners more than chance ({s.win_rate:.0%} vs {base:.0%}, "
                           f"n={s.trades}): candidate for more weight; test in shadow first")
        return out or [f"{n_all} closed trades: no argument differs from chance; keep current weights"]
