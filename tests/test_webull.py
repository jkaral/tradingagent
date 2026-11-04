"""Webull sandbox adapter: signing (documented vector), production refusal, order format, mapping safety."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from invest_agent.broker.webull import (FieldMap, MappingUnconfirmed, ProductionRefused, WebullError, WebullSandbox,
                                        extract_order, extract_positions, sign)
from invest_agent.paper.mirror import client_id, plan_mirror


def test_signature_matches_webull_documented_example():
    headers = {"x-app-key": "776da210ab4a452795d74e726ebd74b6", "x-timestamp": "2022-01-04T03:55:31Z",
               "x-signature-version": "1.0", "x-signature-algorithm": "HMAC-SHA1",
               "x-signature-nonce": "48ef5afed43d4d91ae514aaeafbc29ba", "host": "api.webull.com"}
    body = '{"k1":123,"k2":"this is the api request body","k3":true,"k4":{"foo":[1,2]}}'
    q = {"a1": "webull", "a2": "123", "a3": "xxx", "q1": "yyy"}
    assert sign("/trade/place_order", q, headers, body, "0f50a2e853334a9aae1a783bee120c1f") == "kvlS6opdZDhEBo5jq40nHYXaLvM="


def test_production_host_is_refused():
    with pytest.raises(ProductionRefused):
        WebullSandbox("k" * 32, "s" * 32, host="api.webull.com")


class FakeTransport:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, headers, body, timeout):
        self.calls.append((method, url, headers, body))
        return self.responses.pop(0)


def _client(responses, tmp_path=None):
    t = FakeTransport(responses)
    c = WebullSandbox("APPKEY1234567890", "SECRET1234567890", transport=t, raw_dir=tmp_path, min_interval=0,
                      sleep=lambda s: None, now=lambda: datetime(2026, 11, 4, 23, 0, tzinfo=UTC))
    return c, t


def test_place_limit_sends_documented_body_and_signed_headers(tmp_path):
    c, t = _client([(200, '{"client_order_id":"ia1"}')], tmp_path)
    c.place_limit("ACC1", client_order_id="ia1", symbol="SPY", side="BUY", quantity=3, limit_price=Decimal("540.123"))
    method, url, headers, body = t.calls[0]
    assert method == "POST" and url == "https://api.sandbox.webull.com/trading/orders/place"
    o = json.loads(body)["new_orders"][0]
    assert o == {"client_order_id": "ia1", "combo_type": "NORMAL", "symbol": "SPY", "instrument_type": "EQUITY",
                 "market": "US", "order_type": "LIMIT", "limit_price": "540.12", "quantity": "3", "side": "BUY",
                 "time_in_force": "DAY", "support_trading_session": "CORE", "entrust_type": "QTY"}
    assert body == json.dumps(json.loads(body), separators=(",", ":"))  # the exact bytes that were signed
    for h in ("x-app-key", "x-timestamp", "x-signature", "x-signature-algorithm", "x-signature-nonce", "x-version"):
        assert h in headers
    assert "SECRET1234567890" not in "".join(p.read_text() for p in tmp_path.iterdir())  # raw files are redacted


def test_rejects_short_selling_and_fractional():
    c, _ = _client([])
    with pytest.raises(ValueError):
        c.place_limit("A", client_order_id="x", symbol="SPY", side="SHORT", quantity=1, limit_price=Decimal(1))
    with pytest.raises(ValueError):
        c.place_limit("A", client_order_id="x", symbol="SPY", side="BUY", quantity=0, limit_price=Decimal(1))


def test_retries_on_429_then_raises_on_error():
    c, t = _client([(429, ""), (403, '{"msg":"forbidden"}')])
    with pytest.raises(WebullError) as e:
        c.accounts()
    assert e.value.status == 403 and len(t.calls) == 2


def test_position_mapping_fails_loudly_instead_of_guessing():
    assert extract_positions({"data": [{"symbol": "SPY", "quantity": "3"}]}, FieldMap()) == {"SPY": Decimal("3")}
    assert extract_positions({"data": []}, FieldMap()) == {}
    with pytest.raises(MappingUnconfirmed):
        extract_positions({"data": [{"ticker_code": "SPY", "amount": 3}]}, FieldMap())
    with pytest.raises(MappingUnconfirmed):
        extract_positions({"holdings_v9": [{"x": 1}]}, FieldMap())


def test_order_view_extraction():
    v = extract_order({"data": [{"client_order_id": "ia1", "status": "FILLED", "filled_quantity": "3",
                                 "filled_price": "540.10"}]}, FieldMap(), "ia1")
    assert v.status == "FILLED" and v.filled_qty == 3 and v.avg_price == Decimal("540.10")
    assert extract_order({"data": []}, FieldMap(), "ia1") is None


def _log(day, orders, fills=()):
    log = [{"day": str(day), "agent": "Execution", "message": "PaperFill", "body": f} for f in fills]
    log.append({"day": str(day), "agent": "RiskCompliance", "message": "PreTradeCheck",
                "body": {"approved": len(orders), "notes": [], "orders": orders}})
    return log


def test_mirror_places_only_the_difference_and_never_oversells():
    d = date(2026, 11, 4)
    log = _log(d, [{"instrument_id": "SPY", "side": "BUY", "quantity": "4", "limit_price": "756.00"}],
               fills=["BUY 2 QQQ @ 950.0000"])
    mp = plan_mirror(log, d, {"SPY", "QQQ", "MSFT"}, {"QQQ": Decimal(2), "MSFT": Decimal(5)}, Decimal("1.40"),
                     {"MSFT": Decimal("700")})
    got = {(o.symbol, o.side, o.quantity) for o in mp.orders}
    assert got == {("SPY", "BUY", 4), ("MSFT", "SELL", 5)}  # QQQ already matches; MSFT is not in the model book
    spy = next(o for o in mp.orders if o.symbol == "SPY")
    assert spy.limit_usd == Decimal("540.00") and spy.client_order_id == client_id(d, "SPY", "BUY", 4)
    assert len(spy.client_order_id) <= 32


def test_mirror_respects_order_cap():
    d = date(2026, 11, 4)
    log = _log(d, [{"instrument_id": "SPY", "side": "BUY", "quantity": "40", "limit_price": "756.00"}])
    mp = plan_mirror(log, d, {"SPY"}, {}, Decimal("1.40"), {}, max_order_usd=Decimal("10000"))
    assert not mp.orders and "exceeds" in mp.skipped[0]
