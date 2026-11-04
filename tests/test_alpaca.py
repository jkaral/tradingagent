"""Alpaca paper adapter and the autonomous mirror step."""

import json
from datetime import date
from decimal import Decimal

import pytest

from invest_agent.broker.alpaca import AlpacaError, AlpacaPaper, LiveRefused, order_view
from invest_agent.paper import pipeline
from invest_agent import secretstore


class T:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, body))
        return self.responses.pop(0)


def _c(responses):
    t = T(responses)
    return AlpacaPaper("PKTESTKEY123", "SECRETVALUE123", transport=t, min_interval=0, sleep=lambda s: None), t


def test_live_host_is_refused():
    with pytest.raises(LiveRefused):
        AlpacaPaper("k", "s", host="api.alpaca.markets")


def test_order_body_matches_docs():
    c, t = _c([(200, '{"id":"x","status":"accepted"}')])
    c.place_limit(client_order_id="ia1", symbol="SPY", side="BUY", quantity=3, limit_price=Decimal("540.129"))
    m, url, h, body = t.calls[0]
    assert m == "POST" and url == "https://paper-api.alpaca.markets/v2/orders"
    assert h["APCA-API-KEY-ID"] == "PKTESTKEY123" and "APCA-API-SECRET-KEY" in h
    assert json.loads(body) == {"symbol": "SPY", "qty": "3", "side": "buy", "type": "limit", "time_in_force": "day",
                                "limit_price": "540.12", "client_order_id": "ia1", "extended_hours": False}
    with pytest.raises(ValueError):
        c.place_limit(client_order_id="ia1", symbol="SPY", side="SHORT", quantity=1, limit_price=Decimal(1))


def test_positions_and_unknown_order():
    c, _ = _c([(200, '[{"symbol":"SPY","qty":"3","side":"long"},{"symbol":"QQQ","qty":"2","side":"long"}]'),
               (404, '{"message":"order not found"}'), (500, "boom")])
    assert c.positions() == {"SPY": Decimal(3), "QQQ": Decimal(2)}
    assert c.order_by_client_id("nope") is None
    with pytest.raises(AlpacaError):
        c.order_by_client_id("x")
    assert order_view({"status": "filled", "filled_qty": "3", "filled_avg_price": "540.1"})["avg_price"] == Decimal("540.1")


class FakeAlpaca:
    def __init__(self, positions=None):
        self.orders, self.placed, self._pos = {}, [], positions or {}

    def account(self):
        return {"status": "ACTIVE", "equity": "100000", "trading_blocked": False}

    def positions(self):
        return dict(self._pos)

    def order_by_client_id(self, cid):
        return self.orders.get(cid)

    def place_limit(self, *, client_order_id, symbol, side, quantity, limit_price):
        self.orders[client_order_id] = {"status": "accepted", "filled_qty": "0", "filled_avg_price": None}
        self.placed.append((symbol, side, quantity, limit_price))
        return {"id": "o1", "status": "accepted"}


class _Close:
    close = Decimal("756")


class _Prices:
    def latest(self, s, eod):
        return _Close()


class _World:
    currencies = {"AAA.TO": "CAD", "BBB": "USD"}
    fx = {date(2026, 11, 4): Decimal("1.40")}
    prices = _Prices()


class _R:
    def __init__(self, log):
        self.log = log


LOG = [{"day": "2026-11-04", "agent": "RiskCompliance", "message": "PreTradeCheck", "body": {"approved": 2, "notes": [], "orders": [
    {"instrument_id": "BBB", "side": "BUY", "quantity": "4", "limit_price": "756.00"},
    {"instrument_id": "AAA.TO", "side": "BUY", "quantity": "9", "limit_price": "40.00"}]}}]


def _cfg(tmp_path):
    return pipeline.PaperConfig(start_date=date(2026, 11, 4), capital=Decimal(5000), symbols=["AAA.TO", "BBB"],
                                root=str(tmp_path), alpaca_enabled=True)


def test_alpaca_step_places_once_and_respects_kill_switch(tmp_path, monkeypatch):
    fa, att = FakeAlpaca(), []
    args = (tmp_path, date(2026, 11, 4), _World(), {"lab": _R(LOG)})
    out = pipeline._alpaca(_cfg(tmp_path), *args, {"ok": True}, att, lambda c, r: fa)
    assert out["status"] == "OK" and fa.placed == [("BBB", "BUY", 4, Decimal("540.00"))]  # US only, CAD -> USD
    out2 = pipeline._alpaca(_cfg(tmp_path), *args, {"ok": True}, att, lambda c, r: fa)
    assert len(fa.placed) == 1 and out2["placed"][0]["result"] == "ALREADY_PLACED"
    assert pipeline._alpaca(_cfg(tmp_path), *args, {"ok": False}, att, lambda c, r: fa)["status"] == "STOPPED_BY_CHECKS"
    monkeypatch.setenv("IA_KILL", "1")
    assert pipeline._alpaca(_cfg(tmp_path), *args, {"ok": True}, att, lambda c, r: fa)["status"] == "KILL_SWITCH"
    assert len(fa.placed) == 1


def test_alpaca_step_without_keys_reports_and_continues(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("IA_ALPACA_PAPER_KEY_ID", raising=False)
    att = []
    out = pipeline._alpaca(_cfg(tmp_path), tmp_path, date(2026, 11, 4), _World(), {"lab": _R(LOG)}, {"ok": True}, att, None)
    assert out["status"] == "NO_KEYS" and "IA_ALPACA_PAPER_KEY_ID" in att[0]


def test_ci_secrets_come_from_environment_only_in_github_actions(monkeypatch):
    monkeypatch.setenv("IA_ALPACA_PAPER_KEY_ID", "PKFROMCI")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(secretstore, "_kr", lambda: type("K", (), {"get_password": lambda *a: None})())
    with pytest.raises(secretstore.SecretMissing):
        secretstore.get("alpaca.paper.key_id")  # outside CI the environment variable is ignored
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert secretstore.get("alpaca.paper.key_id") == "PKFROMCI"
