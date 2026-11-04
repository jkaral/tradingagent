"""End-to-end daily cycle on synthetic Yahoo-format data with a fake Webull sandbox."""

import hashlib
import json
import math
import random
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from invest_agent.paper import pipeline

TOR = ZoneInfo("America/Toronto")
SYMS = ["AAA.TO", "BBB"]


def _sessions(start, n):
    d, out = start, []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _yahoo(sym, ccy, days, seed):
    rng, px, ts, o, h, l, c, v = random.Random(seed), 50.0, [], [], [], [], [], []
    for i, d in enumerate(days):
        drift = 0.004 if (i // 40) % 2 == 0 else -0.004  # regimes, so rules produce signals
        op = px * math.exp(rng.gauss(0, 0.004))
        px = px * math.exp(drift + rng.gauss(0, 0.012))
        ts.append(int(datetime.combine(d, time(9, 30), TOR).timestamp()))
        o.append(op); c.append(px); h.append(max(op, px) * 1.006); l.append(min(op, px) * 0.994); v.append(3e6)
    meta = {"symbol": sym, "currency": ccy, "instrumentType": "ETF", "exchangeName": "X", "gmtoffset": -18000}
    return json.dumps({"chart": {"result": [{"meta": meta, "timestamp": ts, "indicators": {
        "quote": [{"open": o, "high": h, "low": l, "close": c, "volume": v}]}, "events": {}}]}}).encode()


def _fake_fetcher(days):
    files = {"AAA.TO.json": _yahoo("AAA.TO", "CAD", days, 1), "BBB.json": _yahoo("BBB", "USD", days, 2),
             "FXUSDCAD.json": json.dumps({"observations": [{"d": str(d), "FXUSDCAD": {"v": "1.3500"}} for d in days]}).encode()}

    def fetch(symbols, root, now=None):
        out = root / now.strftime("%Y%m%dT%H%M%SZ")
        out.mkdir(parents=True)
        man = {"files": {}}
        for k, b in files.items():
            (out / k).write_bytes(b)
            man["files"][k] = hashlib.sha256(b).hexdigest()
        (out / "manifest.json").write_text(json.dumps(man))
        return out
    return fetch


class FakeSandbox:
    def __init__(self):
        self.orders, self.placed = {}, []

    def order(self, acct, cid):
        o = self.orders.get(cid)
        return {"data": [o]} if o else {"data": []}

    def positions(self, acct):
        return {"data": []}

    def place_limit(self, acct, *, client_order_id, symbol, side, quantity, limit_price):
        self.orders[client_order_id] = {"client_order_id": client_order_id, "status": "SUBMITTED",
                                        "filled_quantity": "0"}
        self.placed.append((client_order_id, symbol, side, quantity, limit_price))
        return {"client_order_id": client_order_id}


@pytest.mark.slow
def test_daily_cycle_end_to_end_and_idempotent(tmp_path, monkeypatch):
    monkeypatch.chdir(Path(__file__).resolve().parents[1])  # config/learning-prior.json
    days = _sessions(date(2025, 1, 6), 330)
    start = days[-15]
    cfg = pipeline.PaperConfig(start_date=start, capital=Decimal(5000), symbols=SYMS, benchmark="AAA.TO",
                               owner_profile=str(tmp_path / "none.toml"), root=str(tmp_path / "paper"),
                               variants=["champion", "lab", "lab_calibrated"], mirror_enabled=True,
                               webull_account_id="SANDBOX1", webull_fields_confirmed=True)
    sb = FakeSandbox()
    now = datetime.combine(days[-1], time(19, 0), TOR).astimezone(UTC)
    s = pipeline.run_day(cfg, now=now, fetcher=_fake_fetcher(days), broker_factory=lambda c, r: sb)
    assert s["decision_day"] == str(days[-1]) and s["status"] == "OK", s.get("attention")
    assert s["checks"]["clock_guard_violations"] == 0 and all(p["identical"] for p in s["checks"]["proof"])
    assert set(s["variants"]) == {"champion", "lab", "lab_calibrated"}
    assert (tmp_path / "paper" / "reports" / "latest.md").exists()
    assert (tmp_path / "paper" / "learning" / "calibration_history.jsonl").exists()
    assert s["mirror"]["status"] == "OK"
    s2 = pipeline.run_day(cfg, now=now, offline=True, broker_factory=lambda c, r: sb)  # same day, offline
    assert s2["decision_day"] == s["decision_day"] and s2["variants"]["lab"]["return"] == s["variants"]["lab"]["return"]


class _Close:
    close = Decimal("756")


class _Prices:
    def latest(self, s, eod):
        return _Close()


class _World:
    currencies = {"AAA.TO": "CAD", "BBB": "USD"}
    fx = {date(2026, 11, 4): Decimal("1.40")}
    prices = _Prices()


class _Result:
    def __init__(self, log):
        self.log = log


def test_ticket_lists_exact_orders_in_listing_currency(tmp_path):
    d = date(2026, 11, 4)
    log = [{"day": str(d), "agent": "Execution", "message": "PaperFill", "body": "BUY 3 AAA.TO @ 40.0000"},
           {"day": str(d), "agent": "RiskCompliance", "message": "PreTradeCheck", "body": {"approved": 2, "notes": [], "orders": [
               {"instrument_id": "BBB", "side": "BUY", "quantity": "4", "limit_price": "756.00"},
               {"instrument_id": "AAA.TO", "side": "SELL", "quantity": "3", "limit_price": "39.50"}]}}]
    cfg = pipeline.PaperConfig(start_date=d, capital=Decimal(5000), symbols=SYMS, root=str(tmp_path))
    t = pipeline.write_ticket(tmp_path, d, cfg, _World(), _Result(log), True, "f" * 64)
    assert t["orders"] == [
        {"symbol": "BBB", "exchange": "US", "side": "BUY", "quantity": 4, "order_type": "LIMIT", "limit_price": "540.00",
         "currency": "USD", "time_in_force": "DAY"},
        {"symbol": "AAA", "exchange": "TSX", "side": "SELL", "quantity": 3, "order_type": "LIMIT", "limit_price": "39.50",
         "currency": "CAD", "time_in_force": "DAY"}]
    assert t["expected_positions"] == {"BBB (US)": 4}
    md = (tmp_path / "tickets" / "latest.md").read_text()
    assert "Paste this" in md and t["hash"] in md
    bad = pipeline.write_ticket(tmp_path, d, cfg, _World(), _Result(log), False, "f" * 64)
    assert bad["status"].startswith("DO NOT ENTER")
    assert "Paste this" not in (tmp_path / "tickets" / "latest.md").read_text()


def test_mirror_step_places_us_orders_once_and_respects_kill_switch(tmp_path):
    d = date(2026, 11, 4)
    log = [{"day": str(d), "agent": "RiskCompliance", "message": "PreTradeCheck", "body": {"approved": 2, "notes": [], "orders": [
        {"instrument_id": "BBB", "side": "BUY", "quantity": "4", "limit_price": "756.00"},
        {"instrument_id": "AAA.TO", "side": "BUY", "quantity": "9", "limit_price": "40.00"}]}}]
    cfg = pipeline.PaperConfig(start_date=d, capital=Decimal(5000), symbols=SYMS, root=str(tmp_path),
                               mirror_enabled=True, webull_account_id="SANDBOX1", webull_fields_confirmed=True)
    sb, att = FakeSandbox(), []
    res = {"lab": _Result(log)}
    m = pipeline._mirror(cfg, tmp_path, d, _World(), res, {"ok": True}, att, lambda c, r: sb)
    assert [(s, side, q, px) for _, s, side, q, px in sb.placed] == [("BBB", "BUY", 4, Decimal("540.00"))]  # CAD 756 / 1.40
    m2 = pipeline._mirror(cfg, tmp_path, d, _World(), res, {"ok": True}, att, lambda c, r: sb)
    assert len(sb.placed) == 1 and m2["placed"][0]["result"] == "ALREADY_PLACED"
    assert pipeline._mirror(cfg, tmp_path, d, _World(), res, {"ok": False}, att, lambda c, r: sb)["status"] == "STOPPED_BY_CHECKS"
    (tmp_path / "KILL").write_text("x")
    assert pipeline._mirror(cfg, tmp_path, d, _World(), res, {"ok": True}, att, lambda c, r: sb)["status"] == "KILL_SWITCH"
    assert len(sb.placed) == 1


def test_waits_before_start_date(tmp_path, monkeypatch):
    monkeypatch.chdir(Path(__file__).resolve().parents[1])
    days = _sessions(date(2025, 1, 6), 100)
    cfg = pipeline.PaperConfig(start_date=days[-1] + timedelta(days=7), capital=Decimal(5000), symbols=SYMS,
                               benchmark="AAA.TO", root=str(tmp_path / "paper"), variants=["champion"])
    now = datetime.combine(days[-1], time(19, 0), TOR).astimezone(UTC)
    s = pipeline.run_day(cfg, now=now, fetcher=_fake_fetcher(days))
    assert s["status"].startswith("WAITING")
    assert not (tmp_path / "paper" / ".lock").exists()
