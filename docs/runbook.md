# Recovery and kill-switch runbook

## Kill switch
```
invest-agent kill-switch on
```
- Takes effect **immediately for new submissions**. It is checked inside the reservation transaction and
  again just before sending.
- It does **not** cancel orders already at a broker. The command lists orders that may still be live.
  Cancel each (`invest-agent cancel --order ...` in paper mode, or in the broker app for manual orders) and
  treat an order as cancelled only once the broker **confirms** it. A cancel that times out stays
  `CANCEL_PENDING`, and its reservation stays held.
- Turning it off (`kill-switch off`) does not resubmit anything.

## After a crash or restart
1. Run any execution command (e.g. `paper-submit`). It starts **paused**, runs `recover()`, then reconciles.
2. `recover()` treats outbox rows in `PENDING`/`UNKNOWN` as *possibly sent*. It looks each up by client
   order id. If found, it records the broker state. If absent, it resends only if the broker de-duplicates
   client ids. Otherwise the order is marked `FROZEN_FOR_REVIEW`.
3. If reconciliation is not `RECONCILED`, the system stays paused and prints the differences.
4. `invest-agent status` shows open/frozen orders, active reservations and audit-chain integrity.

## Frozen order (ambiguous submission)
1. Check the broker directly: does an order with that client reference or those details exist?
2. Record what you found: `invest-agent resolve-frozen --config ... --order ORD-... --absent`, or
   (paper mode) `--broker-order-id P000123` to read the order's actual status. Reservations remain until you
   resolve it, so capacity cannot be double-spent.
3. Never "just resubmit": that is how duplicate orders happen.

## Reconciliation mismatch
1. Look at the diffs printed by `import-holdings`. Typical causes: activity you did not record (a manual fill,
   dividend or fee), an export taken before settlement, or a corporate action.
2. Record the missing activity (`record-fill`) and re-import a fresh export, **or**
3. If the export is right and the internal book is wrong, accept it explicitly:
   `invest-agent accept-snapshot --snapshot SNAP-... --note "verified against Oct statement"` (audited).

## Missed scheduled review
Run `invest-agent review` once. It covers the **current** period only. Re-running in the same period returns
the stored run (no duplicate proposals). Missed periods are never back-filled with trades.

## Drawdown pause
When the time-weighted drawdown exceeds `drawdown_review_threshold`, reviews return `BLOCKED` with
`DRAWDOWN_REVIEW_PAUSE`. **Nothing is sold automatically.** Review your situation. Continuing requires a new
policy version, and any liquidation policy must be specified and approved separately.

## Model outage
Research notes are optional. A model outage or exhausted budget yields "no note". Every deterministic check
and the review run unchanged.

## Backups
```
invest-agent backup --dest backups/state-YYYYMMDD.db
invest-agent verify-backup --file backups/state-YYYYMMDD.db   # restores to a temp dir, runs integrity + audit-chain checks
```
Keep backups outside the repository (already git-ignored) and on encrypted storage. Periodically record the
audit head hash shown by `status` somewhere independent. The hash chain detects changes made through
ordinary means; it is **not tamper-proof** against someone with write access to both the database and your
recorded hashes.

## Stage 6 (live execution): prerequisites, none of which are currently met
1. Written, current authorisation from the broker for third-party automated access to your account type,
   referenced in `broker_permission_evidence`.
2. An adapter implementing that authorised interface only, with capability discovery reporting
   `SUPPORTED_AUTHORIZED`.
3. A non-hypothetical policy with every field in `missing_for_live()` set and approved by you.
4. Tax-professional review of the intended activity per account.
5. Your explicit activation instruction, recorded in the audit log.
