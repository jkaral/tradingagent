"""Webull OpenAPI adapter for the SANDBOX (paper / test) environment only.

What is verified (docs read 2026-11-04, developer.webull.com):
* Sandbox trading host ``api.sandbox.webull.com``; region id ``us``. Sandbox Trading API applications are
  approved automatically. The OpenAPI covers US stocks and ETFs only (market ``US``); Canadian
  listings are not documented, so only US instruments can be mirrored here.
* Request signing (HMAC-SHA1 over path, sorted query + signing headers, and the upper-case MD5 of the
  body; key = app_secret + "&"). ``sign`` reproduces the documented worked example exactly (tested).
* Endpoints: GET /trading/accounts/list, GET /trading/assets/balances/get, GET /trading/assets/positions/list,
  POST /trading/orders/place ({"account_id", "new_orders": [...]}), POST /trading/orders/cancel
  ({"account_id", "client_order_id"}), GET /trading/orders/get, GET /trading/orders/open-orders/list.
* Order fields: client_order_id (<= 32 chars, unique per account), combo_type NORMAL, symbol,
  instrument_type EQUITY, market US, order_type LIMIT, limit_price and quantity as strings, side BUY/SELL,
  time_in_force DAY, support_trading_session CORE, entrust_type QTY.

What is NOT confirmed (the reference pages show no schemas):
* the query-parameter name for the account on GET endpoints (``account_id`` assumed, configurable);
* response field names for positions, balances and order status. ``FieldMap`` holds candidates and
  ``extract_*`` fail loudly (``MappingUnconfirmed``) rather than guess; the first ``webull check`` saves
  the raw responses so the owner can confirm them.

Production (``api.webull.com``) is refused by this build. Nothing here can move money or withdraw.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Protocol

from ..secretstore import Redactor

SANDBOX_HOST = "api.sandbox.webull.com"
REFUSED_HOSTS = ("api.webull.com",)  # production: not reachable from this build
REGION = "us"
SIGNING_HEADERS = ("x-app-key", "x-signature-algorithm", "x-signature-nonce", "x-signature-version", "x-timestamp")


class WebullError(RuntimeError):
    def __init__(self, status: int, message: str, body: str = ""):
        super().__init__(f"HTTP {status}: {message}")
        self.status, self.body = status, body


class MappingUnconfirmed(RuntimeError):
    """A response field could not be found with the configured names. Confirm them from the saved raw file."""


class ProductionRefused(PermissionError):
    pass


def sign(path: str, query: dict[str, str], headers: dict[str, str], body: str | None, app_secret: str) -> str:
    """Webull signature (documented algorithm). ``headers`` must include the signing headers and host."""
    items = {**{k: str(v) for k, v in query.items()}, **{k: headers[k] for k in (*SIGNING_HEADERS, "host")}}
    s1 = "&".join(f"{k}={items[k]}" for k in sorted(items))
    s3 = f"{path}&{s1}"
    if body:
        s3 += "&" + hashlib.md5(body.encode("utf-8")).hexdigest().upper()
    digest = hmac.new(f"{app_secret}&".encode(), urllib.parse.quote(s3, safe="").encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


class Transport(Protocol):
    def request(self, method: str, url: str, headers: dict[str, str], body: str | None,
                timeout: float) -> tuple[int, str]: ...


class UrllibTransport:
    def request(self, method, url, headers, body, timeout):
        req = urllib.request.Request(url, data=body.encode() if body else None, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")


@dataclass
class FieldMap:
    """Candidate response field names (unconfirmed until the owner checks a raw response)."""

    list_keys: tuple[str, ...] = ("data", "items", "positions", "orders", "list", "result")
    symbol: tuple[str, ...] = ("symbol", "ticker", "instrument_symbol")
    quantity: tuple[str, ...] = ("quantity", "qty", "position", "holding_quantity", "total_quantity")
    status: tuple[str, ...] = ("status", "order_status")
    filled_qty: tuple[str, ...] = ("filled_quantity", "filled_qty", "executed_quantity")
    avg_price: tuple[str, ...] = ("filled_price", "avg_filled_price", "average_filled_price", "avg_price")
    client_id: tuple[str, ...] = ("client_order_id",)
    account_id: tuple[str, ...] = ("account_id",)
    confirmed: bool = False  # set true in config/paper.toml after checking the raw responses


def _first(d: dict, names: tuple[str, ...]):
    for n in names:
        if n in d and d[n] not in (None, ""):
            return d[n]
    return None


def _rows(raw, fm: FieldMap) -> list[dict]:
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict):
        for k in fm.list_keys:
            v = raw.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
            if isinstance(v, dict):
                inner = _rows(v, fm)
                if inner:
                    return inner
    return []


def extract_positions(raw, fm: FieldMap) -> dict[str, Decimal]:
    rows = _rows(raw, fm)
    out: dict[str, Decimal] = {}
    for r in rows:
        s, q = _first(r, fm.symbol), _first(r, fm.quantity)
        if s is None or q is None:
            raise MappingUnconfirmed(f"position row without symbol/quantity under {fm.symbol}/{fm.quantity}: keys {sorted(r)}")
        out[str(s)] = out.get(str(s), Decimal(0)) + Decimal(str(q))
    if not rows and raw not in ([], {}, None) and not (isinstance(raw, dict) and not any(
            isinstance(v, list) and v for v in raw.values())):
        raise MappingUnconfirmed(f"no position list found under {fm.list_keys}; top-level keys {sorted(raw) if isinstance(raw, dict) else type(raw)}")
    return out


def extract_accounts(raw, fm: FieldMap) -> list[dict]:
    rows = _rows(raw, fm)
    if not rows:
        raise MappingUnconfirmed("no account list found in the account-list response")
    return [{"account_id": _first(r, fm.account_id), "account_type": r.get("account_type")} for r in rows]


@dataclass
class OrderView:
    client_order_id: str
    status: str | None
    filled_qty: Decimal | None
    avg_price: Decimal | None
    raw: dict = field(default_factory=dict)


def extract_order(raw, fm: FieldMap, client_order_id: str) -> OrderView | None:
    rows = _rows(raw, fm) or ([raw] if isinstance(raw, dict) else [])
    for r in rows:
        cid = _first(r, fm.client_id)
        if cid is not None and str(cid) != client_order_id:
            continue
        st = _first(r, fm.status)
        fq, ap = _first(r, fm.filled_qty), _first(r, fm.avg_price)
        if st is None:
            continue
        return OrderView(client_order_id, str(st), None if fq is None else Decimal(str(fq)),
                         None if ap is None else Decimal(str(ap)), r)
    return None


class WebullSandbox:
    """Signed HTTP client for the Webull sandbox. Throttled below the sandbox limits (30 requests / 60 s)."""

    def __init__(self, app_key: str, app_secret: str, *, host: str = SANDBOX_HOST, account_param: str = "account_id",
                 transport: Transport | None = None, raw_dir: Path | None = None, min_interval: float = 2.1,
                 timeout: float = 20.0, sleep=time.sleep, now=lambda: datetime.now(UTC)):
        if host in REFUSED_HOSTS or host != SANDBOX_HOST:
            raise ProductionRefused(f"{host}: this build talks to the Webull SANDBOX only ({SANDBOX_HOST})")
        self.app_key, self._secret, self.host = app_key, app_secret, host
        self.account_param = account_param
        self.transport = transport or UrllibTransport()
        self.raw_dir, self.min_interval, self.timeout = raw_dir, min_interval, timeout
        self._sleep, self._now, self._last = sleep, now, 0.0
        self._redact = Redactor([app_key, app_secret])

    # -------------------------------------------------------------- low level
    def _headers(self) -> dict[str, str]:
        return {"x-app-key": self.app_key, "x-timestamp": self._now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                "x-signature-algorithm": "HMAC-SHA1", "x-signature-version": "1.0",
                "x-signature-nonce": uuid.uuid4().hex, "x-version": "v3", "host": self.host}

    def call(self, method: str, path: str, query: dict | None = None, body: dict | None = None):
        query = {k: str(v) for k, v in (query or {}).items()}
        payload = json.dumps(body, separators=(",", ":")) if body is not None else None
        for attempt in range(4):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)
            h = self._headers()
            h["x-signature"] = sign(path, query, h, payload, self._secret)
            send = {k: v for k, v in h.items() if k != "host"}
            if payload is not None:
                send["Content-Type"] = "application/json"
            url = f"https://{self.host}{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
            status, text = self.transport.request(method, url, send, payload, self.timeout)
            self._last = time.monotonic()
            self._save(path, status, text)
            if status == 429 and attempt < 3:
                self._sleep(5 * (attempt + 1))
                continue
            if status >= 400:
                raise WebullError(status, self._redact(text[:300]), self._redact(text))
            try:
                return json.loads(text) if text else {}
            except json.JSONDecodeError as e:
                raise WebullError(status, "response is not JSON", self._redact(text[:300])) from e
        raise WebullError(429, "rate limited repeatedly")

    def _save(self, path: str, status: int, text: str) -> None:
        if self.raw_dir is None:
            return
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        name = path.strip("/").replace("/", "_") + f"-{self._now():%Y%m%dT%H%M%S}-{status}.json"
        (self.raw_dir / name).write_text(self._redact(text), encoding="utf-8")

    # -------------------------------------------------------------- endpoints
    def accounts(self):
        return self.call("GET", "/trading/accounts/list")

    def balance(self, account_id: str):
        return self.call("GET", "/trading/assets/balances/get", {self.account_param: account_id})

    def positions(self, account_id: str):
        return self.call("GET", "/trading/assets/positions/list", {self.account_param: account_id})

    def open_orders(self, account_id: str):
        return self.call("GET", "/trading/orders/open-orders/list", {self.account_param: account_id})

    def order(self, account_id: str, client_order_id: str):
        return self.call("GET", "/trading/orders/get", {self.account_param: account_id, "client_order_id": client_order_id})

    def place_limit(self, account_id: str, *, client_order_id: str, symbol: str, side: str, quantity: int,
                    limit_price: Decimal):
        if side not in ("BUY", "SELL"):
            raise ValueError("only BUY and SELL (no short selling)")
        if quantity <= 0 or int(quantity) != quantity:
            raise ValueError("whole positive share quantities only")
        if not 0 < len(client_order_id) <= 32:
            raise ValueError("client_order_id must be 1..32 characters")
        order = {"client_order_id": client_order_id, "combo_type": "NORMAL", "symbol": symbol,
                 "instrument_type": "EQUITY", "market": "US", "order_type": "LIMIT",
                 "limit_price": str(Decimal(limit_price).quantize(Decimal("0.01"), rounding="ROUND_DOWN" if side == "BUY"
                                                                     else "ROUND_UP")),
                 "quantity": str(int(quantity)), "side": side,
                 "time_in_force": "DAY", "support_trading_session": "CORE", "entrust_type": "QTY"}
        return self.call("POST", "/trading/orders/place", body={"account_id": account_id, "new_orders": [order]})

    def cancel(self, account_id: str, client_order_id: str):
        return self.call("POST", "/trading/orders/cancel", body={"account_id": account_id, "client_order_id": client_order_id})
