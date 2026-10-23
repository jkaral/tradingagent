"""Persist and load market data in the operational database."""

from __future__ import annotations

import sqlite3

from .db import iso, transaction
from .marketdata import PriceBook
from .schemas import FxRate, MarketObservation


def store_observations(conn: sqlite3.Connection, obs: list[MarketObservation], fx: list[FxRate]) -> int:
    n = 0
    with transaction(conn):
        for o in obs:
            cur = conn.execute(
                "INSERT OR IGNORE INTO market_observations(instrument_id, observed_at, available_at, ingested_at,"
                " provider, dataset_version, adjustment, close, observation_json, content_hash)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (o.instrument_id, iso(o.observed_at), iso(o.available_at), iso(o.ingested_at), o.provider,
                 o.dataset_version, o.adjustment.value, str(o.close), o.model_dump_json(), o.content_hash))
            n += cur.rowcount
        for f in fx:
            conn.execute(
                "INSERT OR IGNORE INTO fx_rates(base, quote, observed_at, available_at, rate, provider) VALUES (?,?,?,?,?,?)",
                (f.base, f.quote, iso(f.observed_at), iso(f.available_at), str(f.rate), f.provider))
    return n


def load_pricebook(conn: sqlite3.Connection) -> PriceBook:
    obs = [MarketObservation.model_validate_json(r[0]) for r in conn.execute("SELECT observation_json FROM market_observations")]
    fx = [FxRate(base=r["base"], quote=r["quote"], rate=r["rate"], observed_at=r["observed_at"],
                 available_at=r["available_at"], provider=r["provider"])
          for r in conn.execute("SELECT * FROM fx_rates")]
    return PriceBook(obs, fx)
