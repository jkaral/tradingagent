"""Alpaca PAPER trading adapter: autonomous, unattended orders against Alpaca's simulated account.

Verified from docs.alpaca.markets (2026-11-04):
* paper host ``https://paper-api.alpaca.markets`` (live ``api.alpaca.markets`` is refused here);
  headers ``APCA-API-KEY-ID`` / ``APCA-API-SECRET-KEY``; paper keys differ from live keys.
* GET /v2/account; GET /v2/positions -> list of {symbol, qty (string), avg_entry_price, side "long"/"short"};
  POST /v2/orders {symbol, qty (string), side buy/sell, type limit, time_in_force day, limit_price (string),
  client_order_id (<= 128 chars)}; GET /v2/orders:by_client_order_id?client_order_id=...
* A DAY order submitted after the close is queued for the next trading day.
* Paper fills are simulated against the NBBO (no market impact, slippage or queue position; random
  partial fills 10% of the time; no dividends). They are an independent check, not real exchange fills.
Not documented: the response when a client_order_id is unknown. A 404 is treated as "not placed"; any
other error stops the run rather than risk a duplicate.

US-listed symbols only. Whole shares, BUY/SELL (no shorting), DAY limit orders.
"""

from __future__ import annotations

import json
import time
import urllib.parse
from decimal import Decimal
from pathlib import Path

from ..secretstore import Redactor
from .webull import Transport, UrllibTransport

PAPER_HOST = "paper-api.alpaca.markets"
REFUSED_HOSTS = ("api.alpaca.markets",)


class AlpacaError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


class LiveRefused(PermissionError):
    pass


class AlpacaPaper:
    def __init__(self, key_id: str, secret_key: str, *, host: str = PAPER_HOST, transport: Transport | None = None,
                 raw_dir: Path | None = None, min_interval: float = 0.4, timeout: float = 20.0, sleep=time.sleep):
        if host != PAPER_HOST:
            raise LiveRefused(f"{host}: this build talks to Alpaca PAPER only ({PAPER_HOST})")
        self._key, self._secret, self.host = key_id, secret_key, host
        self.transport = transport or UrllibTransport()
        self.raw_dir, self.min_interval, self.timeout = raw_dir, min_interval, timeout
        self._sleep, self._last = sleep, 0.0
        self._redact = Redactor([key_id, secret_key])

    def call(self, method: str, path: str, query: dict | None = None, body: dict | None = None, *, allow_404=False):
        payload = json.dumps(body, separators=(",", ":")) if body is not None else None
        url = f"https://{self.host}{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
        headers = {"APCA-API-KEY-ID": self._key, "APCA-API-SECRET-KEY": self._secret, "Accept": "application/json"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        for attempt in range(4):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)
            status, text = self.transport.request(method, url, headers, payload, self.timeout)
            self._last = time.monotonic()
            self._save(path, status, text)
            if status == 429 and attempt < 3:
                self._sleep(3 * (attempt + 1))
                continue
            if status == 404 and allow_404:
                return None
            if status >= 400:
                raise AlpacaError(status, self._redact(text[:300]))
            return json.loads(text) if text else {}
        raise AlpacaError(429, "rate limited repeatedly")

    def _save(self, path: str, status: int, text: str) -> None:
        if self.raw_dir is None:
            return
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        name = path.strip("/").replace("/", "_").replace(":", "_") + f"-{time.strftime('%Y%m%dT%H%M%S')}-{status}.json"
        (self.raw_dir / name).write_text(self._redact(text), encoding="utf-8")

    # ------------------------------------------------------------------ endpoints
    def account(self) -> dict:
        return self.call("GET", "/v2/account")

    def positions(self) -> dict[str, Decimal]:
        rows = self.call("GET", "/v2/positions") or []
        out: dict[str, Decimal] = {}
        for r in rows:
            q = Decimal(str(r["qty"]))
            out[str(r["symbol"])] = out.get(str(r["symbol"]), Decimal(0)) + (q if r.get("side", "long") == "long" else -q)
        return out

    def order_by_client_id(self, client_order_id: str) -> dict | None:
        return self.call("GET", "/v2/orders:by_client_order_id", {"client_order_id": client_order_id}, allow_404=True)

    def place_limit(self, *, client_order_id: str, symbol: str, side: str, quantity: int, limit_price: Decimal) -> dict:
        if side not in ("BUY", "SELL"):
            raise ValueError("only BUY and SELL (no short selling)")
        if quantity <= 0 or int(quantity) != quantity:
            raise ValueError("whole positive share quantities only")
        if not 0 < len(client_order_id) <= 128:
            raise ValueError("client_order_id must be 1..128 characters")
        return self.call("POST", "/v2/orders", body={
            "symbol": symbol, "qty": str(int(quantity)), "side": side.lower(), "type": "limit",
            "time_in_force": "day", "limit_price": str(cent_limit(limit_price, side)), "client_order_id": client_order_id,
            "extended_hours": False})


def cent_limit(price, side: str) -> Decimal:
    """Round to the cent without making the limit more aggressive: buys down, sells up."""
    from decimal import ROUND_DOWN, ROUND_UP

    return Decimal(price).quantize(Decimal("0.01"), rounding=ROUND_DOWN if side == "BUY" else ROUND_UP)


def order_view(o: dict | None) -> dict | None:
    if not o:
        return None
    fq, ap = o.get("filled_qty"), o.get("filled_avg_price")
    return {"status": o.get("status"), "filled_qty": Decimal(str(fq)) if fq not in (None, "") else Decimal(0),
            "avg_price": Decimal(str(ap)) if ap not in (None, "") else None}
