"""Mirror one variant's US positions into the Webull SANDBOX account, and measure execution.

Each day: target shares = the variant's holdings after today plus its approved orders for the next
session. The mirror compares that with the sandbox's actual positions and places only the
difference, as DAY limit orders, so it heals itself if a sandbox order did not fill. Client order ids
are deterministic (same day, symbol, side, quantity -> same id), so re-running a day never doubles
an order; existing ids are looked up before placing.

Limits converted back to USD with the Bank of Canada rate of the decision day. Model stops and
targets are NOT placed as resting broker orders yet (the model exits at the next open after its
simulated stop); see status-quo.md, which treats real protective stops as a must-have before live.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, Decimal

FILL = re.compile(r"(?:Side\.)?(BUY|SELL) (\d+) (\S+) @ ([\d.]+)")


def holdings_from_log(log: list[dict]) -> dict[str, int]:
    hold: dict[str, int] = defaultdict(int)
    for m in log:
        if m["message"] == "PaperFill":
            side, q, iid, _ = FILL.search(m["body"]).groups()
            hold[iid] += int(q) if side == "BUY" else -int(q)
        elif m["message"] == "PlanExit" and m["body"]["reason"] not in ("RULE_EXIT", "OPEN_AT_END"):
            hold[m["body"]["instrument"]] = 0
    return {k: v for k, v in hold.items() if v}


def next_session_orders(log: list[dict], decision_day: date) -> list[dict]:
    for m in reversed(log):
        if m["day"] == str(decision_day) and m["message"] == "PreTradeCheck":
            return [o | {"side": str(o["side"]).replace("Side.", "")} for o in m["body"].get("orders", [])]
    return []


def client_id(day: date, symbol: str, side: str, qty: int) -> str:
    return "ia" + hashlib.sha1(f"{day}|{symbol}|{side}|{qty}".encode()).hexdigest()[:30]


@dataclass
class MirrorOrder:
    client_order_id: str
    symbol: str
    side: str
    quantity: int
    limit_usd: Decimal
    model_limit_cad: Decimal | None
    reason: str


@dataclass
class MirrorPlan:
    decision_day: date
    targets: dict[str, int]
    broker: dict[str, int]
    orders: list[MirrorOrder] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def plan_mirror(log: list[dict], decision_day: date, us_symbols: set[str], broker_positions: dict[str, Decimal],
                usdcad: Decimal, last_close_cad: dict[str, Decimal], *, tolerance_bps: Decimal = Decimal("25"),
                max_order_usd: Decimal = Decimal("10000")) -> MirrorPlan:
    held = holdings_from_log(log)
    orders = next_session_orders(log, decision_day)
    target = {s: held.get(s, 0) for s in us_symbols}
    model_limit: dict[tuple[str, str], Decimal] = {}
    for o in orders:
        if o["instrument_id"] in us_symbols:
            q = int(Decimal(str(o["quantity"])))
            target[o["instrument_id"]] += q if o["side"] == "BUY" else -q
            model_limit[(o["instrument_id"], o["side"])] = Decimal(str(o["limit_price"]))
    broker = {s: int(broker_positions.get(s, 0)) for s in us_symbols}
    mp = MirrorPlan(decision_day, {k: v for k, v in target.items() if v}, {k: v for k, v in broker.items() if v})
    tol = tolerance_bps / Decimal(10000)
    for s in sorted(us_symbols):
        delta = max(target.get(s, 0), 0) - broker.get(s, 0)
        if delta == 0:
            continue
        side = "BUY" if delta > 0 else "SELL"
        qty = min(abs(delta), broker.get(s, 0)) if side == "SELL" else delta  # never sell more than held
        if qty <= 0:
            continue
        cad = model_limit.get((s, side))
        if cad is None:  # catch-up order (sandbox diverged from the model): last close +/- tolerance
            if s not in last_close_cad:
                mp.skipped.append(f"{s}: no price for a catch-up order")
                continue
            cad = last_close_cad[s] * (1 + tol if side == "BUY" else 1 - tol)
            reason = "catch-up to model target"
        else:
            reason = "model order for next session"
        usd = (cad / usdcad).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
        if usd * qty > max_order_usd:
            mp.skipped.append(f"{s}: {side} {qty} x {usd} exceeds the {max_order_usd} USD per-order cap")
            continue
        mp.orders.append(MirrorOrder(client_id(decision_day, s, side, qty), s, side, qty, usd,
                                     model_limit.get((s, side)), reason))
    return mp


def model_fill_prices(log: list[dict], day: date, usdcad: Decimal) -> dict[tuple[str, str], Decimal]:
    out = {}
    for m in log:
        if m["day"] == str(day) and m["message"] == "PaperFill":
            side, _, iid, px = FILL.search(m["body"]).groups()
            out[(iid, side)] = (Decimal(px) / usdcad).quantize(Decimal("0.0001"))
    return out
