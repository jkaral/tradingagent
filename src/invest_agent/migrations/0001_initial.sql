-- 0001_initial: operational state for a single-user local deployment.
-- Decimal values are stored as TEXT (exact); CHECK constraints guard sign and shape.

CREATE TABLE accounts (
    account_id      TEXT PRIMARY KEY,
    profile_json    TEXT NOT NULL,
    account_type    TEXT NOT NULL CHECK (account_type IN ('TFSA','FHSA','RRSP','RRIF','NON_REGISTERED','UNKNOWN')),
    mode            TEXT NOT NULL CHECK (mode IN ('RESEARCH','PAPER','MANUAL','LIVE')),
    policy_version  TEXT NOT NULL,
    last_reconciled_at TEXT,
    updated_at      TEXT NOT NULL
);

CREATE TABLE instruments (
    instrument_id   TEXT PRIMARY KEY,
    symbol          TEXT NOT NULL,
    exchange        TEXT NOT NULL,
    currency        TEXT NOT NULL CHECK (currency IN ('CAD','USD')),
    instrument_json TEXT NOT NULL,
    UNIQUE (symbol, exchange)
);

CREATE TABLE policies (
    version         TEXT PRIMARY KEY,
    content_hash    TEXT NOT NULL,
    policy_json     TEXT NOT NULL,
    approved_at     TEXT,
    loaded_at       TEXT NOT NULL
);

CREATE TABLE market_observations (
    instrument_id   TEXT NOT NULL REFERENCES instruments(instrument_id),
    observed_at     TEXT NOT NULL,
    available_at    TEXT NOT NULL CHECK (available_at >= observed_at),
    ingested_at     TEXT NOT NULL,
    provider        TEXT NOT NULL,
    dataset_version TEXT NOT NULL,
    adjustment      TEXT NOT NULL,
    close           TEXT NOT NULL CHECK (CAST(close AS REAL) > 0),
    observation_json TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    PRIMARY KEY (instrument_id, observed_at, provider, dataset_version)
);

CREATE TABLE fx_rates (
    base            TEXT NOT NULL,
    quote           TEXT NOT NULL,
    observed_at     TEXT NOT NULL,
    available_at    TEXT NOT NULL,
    rate            TEXT NOT NULL CHECK (CAST(rate AS REAL) > 0),
    provider        TEXT NOT NULL,
    PRIMARY KEY (base, quote, observed_at, provider)
);

CREATE TABLE cash_ledger (
    entry_id        TEXT PRIMARY KEY,
    account_id      TEXT NOT NULL REFERENCES accounts(account_id),
    currency        TEXT NOT NULL,
    amount          TEXT NOT NULL,
    entry_type      TEXT NOT NULL,
    trade_date      TEXT,
    settlement_date TEXT,
    source_transaction_id TEXT,
    recon_status    TEXT NOT NULL,
    reverses_entry_id TEXT REFERENCES cash_ledger(entry_id),
    book_snapshot_id TEXT,            -- snapshot this entry is applied on top of
    created_at      TEXT NOT NULL,
    UNIQUE (account_id, source_transaction_id, entry_type)
);

CREATE TABLE portfolio_snapshots (
    snapshot_id     TEXT PRIMARY KEY,
    account_id      TEXT NOT NULL REFERENCES accounts(account_id),
    as_of           TEXT NOT NULL,
    source          TEXT NOT NULL,
    cash_json       TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    recon_status    TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

CREATE TABLE position_snapshots (
    snapshot_id     TEXT NOT NULL REFERENCES portfolio_snapshots(snapshot_id),
    instrument_id   TEXT NOT NULL REFERENCES instruments(instrument_id),
    quantity        TEXT NOT NULL CHECK (CAST(quantity AS REAL) >= 0),
    reserved_quantity TEXT NOT NULL DEFAULT '0',
    market_value    TEXT,
    position_json   TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, instrument_id)
);

-- Operational acquisition lots (for the min-holding-period rule only).
-- NOT tax lots; tax ACB lives in tax_records and is computed separately.
CREATE TABLE operational_lots (
    lot_id          TEXT PRIMARY KEY,
    account_id      TEXT NOT NULL,
    instrument_id   TEXT NOT NULL,
    acquired_on     TEXT NOT NULL,
    quantity        TEXT NOT NULL CHECK (CAST(quantity AS REAL) > 0),
    remaining       TEXT NOT NULL CHECK (CAST(remaining AS REAL) >= 0),
    source_ref      TEXT NOT NULL
);

CREATE TABLE review_runs (
    review_run_id   TEXT PRIMARY KEY,
    account_id      TEXT NOT NULL,
    review_key      TEXT NOT NULL,   -- e.g. '2026-10' for a monthly review
    snapshot_id     TEXT NOT NULL,
    policy_version  TEXT NOT NULL,
    outcome         TEXT NOT NULL,
    result_json     TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    superseded_by   TEXT
);
-- SQLite treats NULLs as distinct in UNIQUE; enforce one active run per period explicitly.
CREATE UNIQUE INDEX one_active_review_per_period
    ON review_runs(account_id, review_key) WHERE superseded_by IS NULL;

CREATE TABLE proposals (
    proposal_id     TEXT PRIMARY KEY,
    review_run_id   TEXT NOT NULL REFERENCES review_runs(review_run_id),
    account_id      TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    proposal_json   TEXT NOT NULL,
    outcome         TEXT NOT NULL CHECK (outcome IN ('ALLOW','REVIEW_REQUIRED','BLOCK')),
    status          TEXT NOT NULL CHECK (status IN ('OPEN','APPROVED','EXPIRED','SUPERSEDED','EXECUTED','REJECTED_BY_USER')),
    created_at      TEXT NOT NULL,
    expires_at      TEXT NOT NULL
);

CREATE TABLE approvals (
    approval_id     TEXT PRIMARY KEY,
    proposal_id     TEXT NOT NULL REFERENCES proposals(proposal_id),
    proposal_hash   TEXT NOT NULL,
    policy_version  TEXT NOT NULL,
    approval_json   TEXT NOT NULL,
    approved_at     TEXT NOT NULL,
    expires_at      TEXT NOT NULL,
    revoked_at      TEXT
);

CREATE TABLE orders (
    order_id        TEXT PRIMARY KEY,
    client_order_id TEXT NOT NULL UNIQUE,      -- idempotency key, derived from proposal hash
    proposal_id     TEXT NOT NULL UNIQUE REFERENCES proposals(proposal_id),
    approval_id     TEXT NOT NULL REFERENCES approvals(approval_id),
    account_id      TEXT NOT NULL,
    instrument_id   TEXT NOT NULL,
    side            TEXT NOT NULL CHECK (side IN ('BUY','SELL')),
    order_type      TEXT NOT NULL,
    quantity        TEXT NOT NULL CHECK (CAST(quantity AS REAL) > 0),
    limit_price     TEXT,
    filled_quantity TEXT NOT NULL DEFAULT '0',
    est_notional_base TEXT NOT NULL,
    state           TEXT NOT NULL,
    broker_order_id TEXT,
    broker          TEXT NOT NULL,
    submit_attempts INTEGER NOT NULL DEFAULT 0,
    recon_status    TEXT NOT NULL DEFAULT 'UNRECONCILED',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE order_transitions (
    seq             INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id        TEXT NOT NULL REFERENCES orders(order_id),
    from_state      TEXT,
    to_state        TEXT NOT NULL,
    reason          TEXT NOT NULL,
    at              TEXT NOT NULL
);

CREATE TABLE fills (
    fill_id         TEXT PRIMARY KEY,
    order_id        TEXT NOT NULL REFERENCES orders(order_id),
    broker_fill_id  TEXT,
    quantity        TEXT NOT NULL CHECK (CAST(quantity AS REAL) > 0),
    price           TEXT NOT NULL CHECK (CAST(price AS REAL) > 0),
    currency        TEXT NOT NULL,
    fees            TEXT NOT NULL,
    filled_at       TEXT NOT NULL,
    book_snapshot_id TEXT NOT NULL,   -- snapshot this fill is applied on top of
    recorded_at     TEXT NOT NULL,
    fill_json       TEXT NOT NULL,
    UNIQUE (order_id, broker_fill_id)
);

-- Outbox: durable intent to submit, written in the same transaction as the reservation.
CREATE TABLE outbox (
    outbox_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id        TEXT NOT NULL UNIQUE REFERENCES orders(order_id),
    status          TEXT NOT NULL CHECK (status IN ('PENDING','SENT','UNKNOWN','FROZEN','DONE')),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE reservations (
    reservation_id  TEXT PRIMARY KEY,
    order_id        TEXT NOT NULL REFERENCES orders(order_id),
    account_id      TEXT NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('CASH','QUANTITY')),
    currency        TEXT,
    instrument_id   TEXT,
    amount          TEXT NOT NULL CHECK (CAST(amount AS REAL) >= 0),
    active          INTEGER NOT NULL CHECK (active IN (0,1)),
    created_at      TEXT NOT NULL,
    released_at     TEXT
);

-- Portfolio value history for drawdown (time-weighted) and turnover denominators.
CREATE TABLE valuation_history (
    account_id      TEXT NOT NULL,
    as_of           TEXT NOT NULL,
    total_base      TEXT NOT NULL,
    external_flow_base TEXT NOT NULL DEFAULT '0',  -- contributions(+)/withdrawals(-) since previous row
    source          TEXT NOT NULL,
    PRIMARY KEY (account_id, as_of)
);

CREATE TABLE execution_locks (
    account_id      TEXT PRIMARY KEY,
    owner           TEXT NOT NULL,
    acquired_at     TEXT NOT NULL,
    lease_expires_at TEXT NOT NULL
);

CREATE TABLE system_state (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    updated_by      TEXT NOT NULL
);

CREATE TABLE research_evidence (
    evidence_id     TEXT PRIMARY KEY,
    evidence_json   TEXT NOT NULL,
    content_sha256  TEXT NOT NULL,
    retrieved_at    TEXT NOT NULL
);

CREATE TABLE audit_events (
    seq             INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id        TEXT NOT NULL UNIQUE,
    correlation_id  TEXT NOT NULL,
    actor           TEXT NOT NULL,
    event_type      TEXT NOT NULL,
    occurred_at     TEXT NOT NULL,
    event_json      TEXT NOT NULL,
    prev_hash       TEXT,
    event_hash      TEXT NOT NULL
);

-- Append-only guards. These detect accidental mutation through this application;
-- they are not a security boundary against someone with write access to the file.
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
CREATE TRIGGER proposal_content_immutable BEFORE UPDATE OF proposal_json, content_hash ON proposals
BEGIN SELECT RAISE(ABORT, 'proposal content is immutable'); END;
CREATE TRIGGER fills_no_update BEFORE UPDATE ON fills
BEGIN SELECT RAISE(ABORT, 'fills are immutable; record a correction instead'); END;
