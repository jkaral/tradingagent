"""Account-value milestones that trigger owner notifications (e.g. "time to evaluate a new model").

Each milestone fires ONCE when account equity first reaches its threshold, and re-arms
only after equity falls below ``rearm_fraction`` x threshold (hysteresis, so a value
hovering around the line does not spam alerts). Falling below that level produces a
"consider stepping back" notice. Every alert is recorded in the audit log.

Alerts report how much of the equity came from your own deposits versus trading
gains: reaching $5,000 by depositing $4,800 is not the same signal as growing to it.

A model milestone means "start evaluating this model in shadow mode", never "switch
now": the new model must beat the current one on criteria fixed in advance, and its
monthly cost must stay under ``llm_budget_max_fraction`` of equity.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from . import audit
from .config import load_toml
from .db import get_state, iso, set_state, transaction
from .money import ZERO, round_money, to_decimal


@dataclass(frozen=True)
class Milestone:
    threshold: Decimal
    model: str | None
    action: str


@dataclass(frozen=True)
class MilestonePlan:
    milestones: tuple[Milestone, ...]
    rearm_fraction: Decimal = Decimal("0.8")
    llm_budget_max_fraction: Decimal = Decimal("0.005")


@dataclass
class Alert:
    kind: str  # REACHED or FELL_BELOW
    threshold: Decimal
    model: str | None
    message: str


def load_plan(path: str | Path) -> MilestonePlan:
    r = load_toml(path)
    ms = tuple(sorted((Milestone(to_decimal(m["threshold"]), m.get("model"), m["action"])
                       for m in r.get("milestones", [])), key=lambda m: m.threshold))
    if not ms:
        raise ValueError("no [[milestones]] in profile")
    return MilestonePlan(ms, to_decimal(r.get("milestone_rearm_fraction", "0.8")),
                         to_decimal(r.get("llm_budget_max_fraction", "0.005")))


def _key(account_id: str) -> str:
    return f"milestones:{account_id}"


def check(conn: sqlite3.Connection, account_id: str, plan: MilestonePlan, *, equity: Decimal,
          net_deposits: Decimal, now: datetime, actor: str = "milestones") -> list[Alert]:
    alerts: list[Alert] = []
    gains = equity - net_deposits
    with transaction(conn):
        state = json.loads(get_state(conn, _key(account_id), "{}") or "{}")
        for m in plan.milestones:
            k = str(m.threshold)
            reached = k in state and state[k].get("armed") is False
            if not reached and equity >= m.threshold:
                budget = round_money(equity * plan.llm_budget_max_fraction, "CAD")
                msg = (f"Account equity {round_money(equity, 'CAD')} CAD reached the {m.threshold} CAD milestone "
                       f"({round_money(net_deposits, 'CAD')} from your deposits, {round_money(gains, 'CAD')} from "
                       f"trading). {m.action}")
                if m.model:
                    msg += f" Model budget at this size: up to {budget} CAD/month ({plan.llm_budget_max_fraction:.1%} of equity)."
                if gains <= ZERO:
                    msg += " Note: trading has not added value overall; the milestone was reached through deposits."
                alerts.append(Alert("REACHED", m.threshold, m.model, msg))
                state[k] = {"armed": False, "reached_at": iso(now)}
            elif reached and equity < m.threshold * plan.rearm_fraction:
                alerts.append(Alert("FELL_BELOW", m.threshold, m.model,
                                    f"Equity {round_money(equity, 'CAD')} CAD is below {plan.rearm_fraction:.0%} of the "
                                    f"{m.threshold} CAD milestone. Consider stepping back from {m.model or 'this stage'} "
                                    "if its monthly cost is now above your budget."))
                state[k] = {"armed": True, "fell_below_at": iso(now)}
        set_state(conn, _key(account_id), json.dumps(state, sort_keys=True), actor, now)
        for a in alerts:
            audit.record(conn, actor=actor, event_type=f"MILESTONE_{a.kind}", now=now, input_refs=(account_id,),
                         reasons=(a.message,), payload={"threshold": str(a.threshold), "model": a.model,
                                                       "equity": str(equity), "net_deposits": str(net_deposits)})
    return alerts
