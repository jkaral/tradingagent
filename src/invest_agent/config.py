"""Configuration loading (TOML) and registration in the database.

Configuration files contain no secrets. Account identifiers in config are
internal pseudonymous ids, never broker account numbers.
"""

from __future__ import annotations

import json
import sqlite3
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import audit
from .context import ACTIVE_POLICY_HASH_KEY, ACTIVE_POLICY_KEY
from .costs import CostModel
from .db import get_state, iso, set_state, transaction
from .money import to_decimal
from .schemas import AccountProfile, Instrument, InvestmentPolicy


def _decimals(obj):
    """TOML floats would lose exactness: require numeric strings or integers."""
    if isinstance(obj, float):
        raise ValueError(f"float {obj!r} in config: quote decimal values, e.g. \"0.25\"")
    if isinstance(obj, dict):
        return {k: _decimals(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_decimals(v) for v in obj]
    return obj


def load_toml(path: str | Path) -> dict:
    with open(path, "rb") as fh:
        return _decimals(tomllib.load(fh))


@dataclass(frozen=True)
class AppConfig:
    account: AccountProfile
    policy: InvestmentPolicy
    instruments: dict[str, Instrument]
    costs: CostModel


def load_config(path: str | Path) -> AppConfig:
    raw = load_toml(path)
    policy_raw = raw["policy"]
    if "rolling_limits" in policy_raw:
        policy_raw["rolling_limits"] = tuple(policy_raw["rolling_limits"])
    policy = InvestmentPolicy.model_validate(policy_raw)
    account = AccountProfile.model_validate(raw["account"])
    instruments = {}
    for item in raw.get("instruments", []):
        inst = Instrument.model_validate(item)
        if inst.instrument_id in instruments:
            raise ValueError(f"duplicate instrument_id {inst.instrument_id}")
        instruments[inst.instrument_id] = inst
    for iid in policy.targets:
        if iid not in instruments:
            raise ValueError(f"policy target {iid} is not a registered instrument")
    c = raw.get("costs", {})
    costs = CostModel(
        commission_per_order={k: to_decimal(v) for k, v in c.get("commission_per_order", {}).items()},
        fx_cost_bps=to_decimal(c.get("fx_cost_bps", "150")),
        assumed_half_spread_bps=to_decimal(c.get("assumed_half_spread_bps", "5")),
        slippage_bps=to_decimal(c.get("slippage_bps", "5")),
    )
    return AppConfig(account, policy, instruments, costs)


def register(conn: sqlite3.Connection, cfg: AppConfig, actor: str, now: datetime) -> list[str]:
    """Store account, instruments and policy. A changed policy becomes active
    only under a NEW version string; editing a policy in place is refused."""
    changes = []
    with transaction(conn):
        existing = conn.execute("SELECT content_hash FROM policies WHERE version=?", (cfg.policy.version,)).fetchone()
        if existing and existing[0] != cfg.policy.content_hash:
            raise ValueError(f"policy {cfg.policy.version} already registered with different content; bump the version")
        if not existing:
            conn.execute("INSERT INTO policies(version, content_hash, policy_json, approved_at, loaded_at) VALUES (?,?,?,?,?)",
                         (cfg.policy.version, cfg.policy.content_hash, cfg.policy.model_dump_json(),
                          iso(cfg.policy.approved_at) if cfg.policy.approved_at else None, iso(now)))
            changes.append(f"policy {cfg.policy.version} registered")
        prev = get_state(conn, ACTIVE_POLICY_KEY)
        if prev != cfg.policy.version:
            set_state(conn, ACTIVE_POLICY_KEY, cfg.policy.version, actor, now)
            set_state(conn, ACTIVE_POLICY_HASH_KEY, cfg.policy.content_hash, actor, now)
            changes.append(f"active policy {prev} -> {cfg.policy.version} (open approvals for older versions are now invalid)")
        for inst in cfg.instruments.values():
            conn.execute(
                "INSERT INTO instruments(instrument_id, symbol, exchange, currency, instrument_json) VALUES (?,?,?,?,?) "
                "ON CONFLICT(instrument_id) DO UPDATE SET instrument_json=excluded.instrument_json",
                (inst.instrument_id, inst.symbol, inst.exchange, inst.currency, inst.model_dump_json()))
        a = cfg.account
        conn.execute(
            "INSERT INTO accounts(account_id, profile_json, account_type, mode, policy_version, updated_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(account_id) DO UPDATE SET profile_json=excluded.profile_json, account_type=excluded.account_type, "
            "mode=excluded.mode, policy_version=excluded.policy_version, updated_at=excluded.updated_at",
            (a.account_id, a.model_dump_json(), a.account_type.value, a.mode.value, a.policy_version, iso(now)))
        audit.record(conn, actor=actor, event_type="CONFIG_REGISTERED", now=now, policy_version=cfg.policy.version,
                     payload={"changes": changes, "policy_hash": cfg.policy.content_hash,
                              "account": json.loads(a.model_dump_json())})
    return changes
