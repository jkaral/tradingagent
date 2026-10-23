"""Shared fixtures. All data is synthetic; no real trades or accounts are used."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from invest_agent.broker.paper import PaperBroker
from invest_agent.config import AppConfig, load_config, register
from invest_agent.db import open_db
from invest_agent.execution import ExecutionService
from invest_agent.ledger import SnapshotInput
from invest_agent.marketdata import PriceBook
from invest_agent.reconcile import reconcile
from invest_agent.synthetic import generate

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "examples" / "paper-config.toml"


class Clock:
    def __init__(self, start: datetime):
        self.t = start

    def __call__(self) -> datetime:
        self.t += timedelta(seconds=1)  # strictly increasing timestamps
        return self.t

    def advance(self, **kw) -> None:
        self.t += timedelta(**kw)


@dataclass
class World:
    conn: object
    cfg: AppConfig
    prices: PriceBook
    broker: PaperBroker
    clock: Clock

    def service(self, worker_id: str = "w1", broker=None) -> ExecutionService:
        c = self.cfg
        return ExecutionService(self.conn, broker or self.broker, c.account, c.policy, c.instruments,
                                self.prices, c.costs, self.clock, worker_id=worker_id)

    def reconcile_with_broker(self):
        b = self.broker
        now = self.clock()
        return reconcile(self.conn, SnapshotInput(self.cfg.account.account_id, now, "PAPER_BROKER",
                                                  {p.instrument_id: p.quantity for p in b.get_positions("x")},
                                                  b.get_cash("x")), now)


START = datetime(2026, 10, 23, 14, 0, tzinfo=UTC)


@pytest.fixture(scope="session")
def market():
    obs, fx = generate(date(2026, 6, 1), date(2026, 10, 22), seed=11)
    return obs, fx


@pytest.fixture
def cfg() -> AppConfig:
    return load_config(CONFIG)


@pytest.fixture
def world(cfg, market, tmp_path) -> World:
    from decimal import Decimal as D

    conn = open_db(tmp_path / "state.db")
    clock = Clock(START)
    register(conn, cfg, "test", clock())
    broker = PaperBroker(cash={"CAD": D("6200.00")},
                         positions={"HYP-CA-EQ": D("400"), "HYP-US-EQ": D("180"),
                                    "HYP-INTL-EQ": D("300"), "HYP-CA-BOND": D("450")})
    w = World(conn, cfg, PriceBook(*market), broker, clock)
    w.reconcile_with_broker()  # baseline
    w.reconcile_with_broker()  # second, matching -> RECONCILED
    return w
