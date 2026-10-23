# Capability status

Every feature is in exactly one category. **This project does not trade through Wealthsimple.**

## Implemented (works offline, tested)
- Versioned schemas with Decimal money, UTC timestamps, provenance and content hashes.
- SQLite operational store with versioned migrations, constraints and append-only triggers.
- CSV import of holdings (explicit column mapping; symbol + exchange resolution) and activity exports.
- Reconciliation (BASELINE / RECONCILED / MISMATCH) and audited manual acceptance.
- Point-in-time price book; CSV and Parquet (exact Decimal round-trip, content-hash verified).
- Baseline strategy: contribution-first cash allocation, band-triggered sales, rounding and cost recompute.
- Policy engine with ALLOW / REVIEW_REQUIRED / BLOCK, reason codes, measured values and limits.
- Idempotent monthly or quarterly review runs; proposals with immutable hashes; manual-entry report.
- Hash-bound approvals with expiry, revocation, bounds and policy-version binding.
- Kill switch, pause-until-reconciled restart, account execution lock, atomic reservations.
- Recording of orders you enter manually (`record-fill`), with exceptions flagged.
- Tax-records helper for non-registered accounts: pooled ACB, CAD conversion, ROC/negative ACB,
  splits, potential superficial losses with ACB adjustment, and completeness flags (estimates only).
- Factual activity report.
- Hash-chained audit log, chain verification, backup and verified restore.
- Structured, redacting JSON log formatter; keychain-only secret accessor (no secrets required today).

## Simulated
- Paper broker: submission, de-duplication, lookup, partial fills, cancels, rejects, timeouts, cancel races
  and crash points (fault injection). State persists to `var/paper-broker.json` for CLI use.
- Event-driven backtest on **synthetic** data with three baselines.

## Unsupported (not built; deliberate)
- Margin, short selling, options/derivatives, crypto, leveraged or inverse funds, intraday or news-reactive trading.
- Automatic withdrawals, transfers, account opening, broker switching, paid subscriptions.
- Learned or adaptive strategies, RL, sentiment trading, parameter optimisation.
- Filing returns, making elections, asserting final tax treatment.
- A bundled LLM client. `research.ModelClient` is an interface only, pending your provider and budget choice.
- Real market-data ingestion from a vendor (no vendor chosen; CSV or Parquet you supply is supported).
- Corporate-action ingestion into the live ledger (the backtest models splits and distributions; the tax
  module handles ROC, NCDIS and splits from activity rows).

## Blocked (external dependency)
- **Wealthsimple authentication, account reads, order submission and cancellation.** No authorised
  third-party integration exists (`docs/broker_feasibility.md`). The stub raises on every call.
- **Live mode.** It requires broker authorisation evidence, a complete non-hypothetical policy and your
  explicit activation instruction.
- **Personalised configuration.** It requires your answers (account type, province, holdings, universe,
  targets and limits). Until then only the hypothetical paper portfolio exists.
