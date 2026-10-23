# Architecture and schemas

The smallest design that satisfies the requirements: a single-process Python 3.13 CLI, SQLite for durable
operational state, Parquet/CSV for market history, and pydantic for boundary schemas. There are no
autonomous agents. The research assistant is optional and has no authority.

```
            user-provided exports (CSV)          market data (CSV/Parquet, point-in-time)
                       │                                      │
                 importers.py                     marketdata.py / store.py
                       │                                      │
                       ▼                                      ▼
   reconcile.py ──► ledger.py (snapshots, fills, cash, reservations, lots) ◄── execution.py
                       │                                      ▲      │
                       ▼                                      │      ▼
   review.py ─► portfolio.py (valuation) ─► strategy.py ─► policy.py ─► approvals.py ─► broker/*
        │                                                                       paper.py   (SIMULATED)
        ▼                                                                       wealthsimple.py (STUB, blocked)
   report.py (manual tickets)        audit.py (hash-chained log)   tax.py / activity.py (records)
                                                                    backtest.py (same strategy.plan)
   research.py ── untrusted notes only; cannot import policy/approvals/execution/broker/secrets
```

## Components (requirement → module)

| # | Component | Module(s) |
|---|---|---|
| 1 | Configuration and investment policy | `config.py`, `schemas.InvestmentPolicy`, `examples/paper-config.toml` |
| 2 | Market data ingestion and validation | `marketdata.py`, `store.py`, `synthetic.py` |
| 3 | Portfolio accounting and reconciliation | `ledger.py`, `portfolio.py`, `reconcile.py`, `lots.py` |
| 4 | Research assistant | `research.py` (boundary, redaction, budget; no bundled model) |
| 5 | Deterministic strategy engine | `strategy.py` |
| 6 | Policy and risk checks | `policy.py`, `context.py` |
| 7 | Proposed-order planner | `review.py` |
| 8 | Approval workflow | `approvals.py` |
| 9 | Broker adapter | `broker/base.py`, `broker/paper.py`, `broker/wealthsimple.py` (stub) |
| 10 | Backtester and paper simulator | `backtest.py`, `broker/paper.py` |
| 11 | Audit log and reporting | `audit.py`, `report.py`, `activity.py`, `tax.py` |
| 12 | Scheduling and operational health | `review.review_key` (period idempotency), `execution.recover/pause`, `cli status/backup/verify-backup` |

## Financial arithmetic
- `Decimal` everywhere for money, prices and quantities. `to_decimal` rejects floats, and so do TOML config
  values (quote them).
- Quantities round **down** to the instrument increment; limit prices round toward the conservative side
  of the tick. Reported money rounds half-even to cents.
- Statistics (TWR, volatility, IRR) use floats in `performance.py`, for reporting only.
- Stored as `TEXT` in SQLite (exact), with `CHECK` constraints on sign.

## Time
UTC internally (`UtcDatetime` rejects naive timestamps). `MarketObservation` separates `observed_at`
(event) from `available_at` (when a strategy could know it) and `ingested_at`. Every lookup goes through
`PriceBook.latest(iid, as_of)`, which only sees `available_at <= as_of`. Scheduling and display use
`America/Toronto`.

## Schemas (`schemas.py`, `SCHEMA_VERSION = "1.0"`)
All are frozen, `extra="forbid"`, with explicit currencies and units.

| Schema | Key fields / rules |
|---|---|
| `AccountProfile` | internal `account_id`, `owner_pseudonym`, broker, `AccountType`, base ccy, permitted asset classes, `OperationalMode`, `broker_permission_evidence` (None = unverified), policy version, last reconciliation, `hypothetical` |
| `Instrument` | stable `instrument_id`, optional broker id, symbol + **exchange**, currency, asset class, calendar, tick size, quantity increment, fractional order types, restrictions, corporate-action refs, `identical_property_key` for ACB pooling |
| `MarketObservation` | instrument, `observed_at`/`available_at`/`ingested_at`, provider + dataset version, RAW/adjusted, OHLCV + bid/ask, quality flags, content hash; validates high ≥ low, ask ≥ bid, available ≥ observed |
| `FxRate` | base/quote, rate, observed/available timestamps, provider |
| `CashLedgerEntry` | account, ccy, signed amount, type, trade/settlement dates, source txn id, recon status, reversal ref |
| `PositionSnapshot` | quantity, reserved quantity (≤ quantity), value + timestamp, **tax** cost-basis *reference* (operational lots kept separately), source, recon status |
| `InvestmentPolicy` | version, approval, targets + cash target (must sum to 1), min/max weights, cash reserve, schedule, bands, sales permission, min/max order notional, optional min holding days (defined operationally), `RollingLimit`s (each with explicit window, measured quantity and written definition), order types, spread/liquidity/freshness limits, drawdown review threshold, approval mode/TTLs, exception rules; `missing_for_live()` lists unset required limits |
| `ResearchEvidence` | source, published/retrieved timestamps, model/dataset version, claim, uncertainty, sha256, `untrusted=True` |
| `TradeProposal` | id, review run, snapshot id, policy version **and hash**, instrument, side, qty, ccy, order type, limit, reference price + time, est. notional/fees/FX, weights before/after, strategy, reason, evidence refs, full `PolicyDecision`, created/expiry; `content_hash` over material fields |
| `Approval` | proposal hash, policy version, approver, time, expiry, approved bounds (qty, limit, notional), revocation |
| `Fill` / orders table | internal and broker ids, proposal, **client order id = hash-derived idempotency key**, requested/filled qty, state, fills with price/fees/ccy/time, recon status |
| `AuditEvent` | event + correlation id, actor, type, time, input/output refs, policy and software versions, reasons, `prev_hash` |

The database schema is in `src/invest_agent/migrations/0001_initial.sql`, applied by a versioned migration
runner (`db.migrate`). Triggers make `audit_events` and `fills` append-only and proposal content immutable.

## Order state machine (`orderstate.py`)
```
PROPOSED → VALIDATED → AWAITING_APPROVAL → APPROVED → SUBMITTING → ACKNOWLEDGED → PARTIALLY_FILLED → FILLED
SUBMITTING → SUBMISSION_UNKNOWN → (lookup) ACKNOWLEDGED | … | FROZEN_FOR_REVIEW | SUBMITTING (only if absent AND broker dedupes)
ACKNOWLEDGED/PARTIALLY_FILLED → CANCEL_PENDING → CANCELLED | FILLED (fill won the race) | EXPIRED
any open → REJECTED / EXPIRED;  FROZEN_FOR_REVIEW → resolved only by a human
```
In this implementation the PROPOSED to APPROVED stages live on the proposal (`proposals.status`, approvals
table). Order rows start at SUBMITTING.

## Execution protocol (`execution.py`)
1. **Mode guard:** PAPER requires `SIMULATED` submit; LIVE requires `SUPPORTED_AUTHORIZED` plus live checks.
   MANUAL never submits.
2. **Phase A**, in one `BEGIN IMMEDIATE` transaction: account execution lock (leased); duplicate check
   (one order per proposal, enforced by a UNIQUE constraint); **revalidation** of all policy checks with fresh
   prices, FX, balances, reservations, approval hash, expiry and policy version; insert order + reservation +
   outbox row + audit event.
3. **Phase B:** re-check the kill switch, then send. On timeout → `SUBMISSION_UNKNOWN` → look up by client id.
   Resend only if the broker confirms absence and documents de-duplication; otherwise **freeze**.
4. Fills update the internal book, cash ledger and operational lots, and shrink reservations proportionally.
   Terminal states release reservations.
5. `recover()` at startup treats outbox `PENDING`/`UNKNOWN` as possibly sent and syncs open orders. The CLI
   pauses the system until recovery **and** reconciliation succeed.

## Baseline strategy (`strategy.py`)
V = Σvᵢ + cash; wᵢ = vᵢ/V; dᵢ = wᵢ − tᵢ. Deployable cash = available − max(cash_reserve_min, t_cash·V).
Allocations are proportional to positive shortfalls sᵢ = max(0, tᵢV − vᵢ) and capped at sᵢ. Quantities
are rounded down using the limit price plus fees and FX cost. Sales happen only when allowed **and**
outside the band, limited to unreserved, holding-period-eligible units. Orders are capped at
`max_order_notional` (never split) and dropped below `min_order_notional`. Exposure is recomputed after
rounding, and every trade goes through `policy.evaluate`. An optimiser was **not** added. The baseline is
transparent, and no evidence yet shows an optimiser would materially improve it for a monthly,
four-fund portfolio.

## Backtest (`backtest.py`)
It uses the same `strategy.plan` as live reviews. Decisions are made at 09:00 Toronto on data available
by then. Day limit orders execute against the open with adverse spread and slippage, and never fill on a
high/low cross alone. Volume participation caps produce partial fills, and the rest expires. Sale cash
settles T+n. The model also covers monthly contributions, splits and cash distributions on the ex-date (raw
prices), and FX costs. Baselines: buy-and-hold (contributions held as cash), contributions-only (never
sells), and annual calendar rebalance. Reported metrics: TWR and MWR, max drawdown, volatility, turnover,
costs, cash drag, max concentration, breach days, unfilled orders.
**Not addressed:** survivorship bias in real data (synthetic data has none by construction), taxes, and
learned strategies (none exist; any future learned component needs time-ordered train/validation/test splits
and a final holdout).
