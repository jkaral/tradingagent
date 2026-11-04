"""Daily end-of-day data: raw Yahoo chart JSON (prices, dividends, splits) and Bank of Canada USD/CAD.

Each run downloads into a NEW directory var/paper/data/<UTC timestamp>/ with a manifest of SHA-256
hashes, so every decision can be traced to the exact bytes it used. Downloads are untrusted: they are
parsed only by realsim.read_yahoo / read_boc_fx (numbers only) and validated by the schemas.
Data terms: Yahoo's endpoint is unofficial and for personal use; see status-quo.md.
"""

from __future__ import annotations

import hashlib
import json
import urllib.request
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TOR = ZoneInfo("America/Toronto")
YAHOO = ("https://query1.finance.yahoo.com/v8/finance/chart/{sym}?period1={p1}&period2={p2}"
         "&interval=1d&events=div%2Csplit")
BOC = "https://www.bankofcanada.ca/valet/observations/FXUSDCAD/json?start_date={start}"
UA = "Mozilla/5.0 (compatible; invest-agent-paper/0.1)"
DATA_READY = time(18, 0)  # end-of-day data is treated as available two hours after the 16:00 close


class FetchError(RuntimeError):
    pass


def _get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def decision_cutoff(now: datetime) -> date:
    """The last session whose end-of-day data counts as available at ``now`` (weekends skipped;
    holidays fall out because they have no bar)."""
    local = now.astimezone(TOR)
    d = local.date() if local.time() >= DATA_READY else local.date() - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def fetch_snapshot(symbols: list[str], root: Path, *, start: date = date(2021, 1, 1), now: datetime | None = None,
                   get=_get) -> Path:
    now = now or datetime.now(UTC)
    out = root / now.strftime("%Y%m%dT%H%M%SZ")
    out.mkdir(parents=True, exist_ok=False)
    p1 = int(datetime.combine(start, time(), UTC).timestamp())
    p2 = int(datetime.combine(now.astimezone(TOR).date() + timedelta(days=1), time(), UTC).timestamp())
    manifest = {"fetched_at": now.isoformat(), "files": {}}
    for s in symbols:
        raw = get(YAHOO.format(sym=s, p1=p1, p2=p2))
        try:
            r = json.loads(raw)["chart"]["result"][0]
            assert r["timestamp"] and r["indicators"]["quote"][0]["close"]
        except Exception as e:
            raise FetchError(f"{s}: unexpected response ({e.__class__.__name__}); not using it") from e
        (out / f"{s}.json").write_bytes(raw)
        manifest["files"][f"{s}.json"] = hashlib.sha256(raw).hexdigest()
    raw = get(BOC.format(start=start.isoformat()))
    try:
        assert json.loads(raw)["observations"]
    except Exception as e:
        raise FetchError("Bank of Canada FX: unexpected response") from e
    (out / "FXUSDCAD.json").write_bytes(raw)
    manifest["files"]["FXUSDCAD.json"] = hashlib.sha256(raw).hexdigest()
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return out


def latest_snapshot(root: Path) -> Path | None:
    dirs = sorted(p for p in root.glob("*T*Z") if (p / "manifest.json").exists())
    return dirs[-1] if dirs else None


def verify_snapshot(d: Path) -> None:
    m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    for name, h in m["files"].items():
        if hashlib.sha256((d / name).read_bytes()).hexdigest() != h:
            raise FetchError(f"{d / name} changed after download (hash mismatch)")
