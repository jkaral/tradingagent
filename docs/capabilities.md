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
- Structured, redacting JSON log formatter; keychain-only secret accessor (`secretstore.py`, via `keyring`).
- Five-agent paper team with the bull/bear/chair council, profit detector, and the trade-plan gate
  (stop, target, reward:risk >= 2, risk <= 1% per trade, positive expectancy, earnings and liquidity checks).
- Real-data simulation (`agents/realsim.py`): raw daily bars, Bank of Canada FX, dividends, FX fee, a
  decision-clock guard and truncate/scramble no-look-ahead proofs.
- Daily paper pipeline (`invest-agent-paper`): snapshot, decisions, shadow variants, learning (calibration,
  drift, expectancy intervals, challenger gate, meta-labeling evaluation), reports. See `docs/paper_trading.md`.

## Simulated
- Paper broker: submission, de-duplication, lookup, partial fills, cancels, rejects, timeouts, cancel races
  and crash points (fault injection). State persists to `var/paper-broker.json` for CLI use.
- Webull OpenAPI **sandbox** adapter and mirror (`broker/webull.py`, `paper/mirror.py`), US symbols only.
  Signing is verified against Webull's documented example; it has not yet run against the live sandbox
  (needs your keys). Production is refused by the code.
- Event-driven backtest on **synthetic** data with three baselines.

## Unsupported (not built; deliberate)
- Margin, short selling, options/derivatives, crypto, leveraged or inverse funds, intraday or news-reactive trading.
- Automatic withdrawals, transfers, account opening, broker switching, paid subscriptions.
- Self-modifying strategies, RL, fine-tuning, sentiment trading, automatic parameter optimisation. (The
  learning loop measures and recommends; changes need your approval.)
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
- **Webull live orders.** Production is refused in code. Needs Webull's written permission for a Canadian
  account and your explicit instruction. Webull's OpenAPI documents US markets only.
- **Real earnings calendar.** Single stocks are blocked by the trade-plan gate until one is chosen.

Owner settings (province, loss limits, account type, success criteria) live in `config/owner-profile.toml`;
the paper pipeline's settings are in `config/paper.toml`.
