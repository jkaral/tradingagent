# Paper trading report: 2026-11-24

Run 2026-11-25T05:42:02.061508+00:00 · data snapshot `20261125T054202Z` · SHA-256 `41c7d7eb88a89c96…`

## Needs your attention

- Alpaca paper keys not set: GitHub secret IA_ALPACA_PAPER_KEY_ID is not set (repository Settings → Secrets → Actions)

## Checks

- Clock-guard violations: 0
- No-look-ahead proof (truncate, cut 2026-11-23, 121 messages): identical
- No-look-ahead proof (scramble, cut 2026-11-23, 121 messages): identical

## Variants (paper period to date)

| Variant | Role | Return | VFV (total return) | Max DD | Closed | Win | Expectancy (90% interval) | Next-session orders |
|---|---|---:|---:|---:|---:|---:|---|---|
| champion | champion | +0.00% | -4.25% | 0.0% | 0 | – | – | none |
| lab | lab | +0.00% | -4.25% | 0.0% | 0 | – | – | none |
| lab_council | challenger | +0.00% | -4.25% | 0.0% | 0 | – | – | none |
| lab_no_ev | challenger | +0.00% | -4.25% | 0.0% | 0 | – | – | none |
| lab_swing | challenger | +0.00% | -4.25% | 0.0% | 0 | – | – | none |
| lab_atr_target | challenger | -0.30% | -4.25% | 0.3% | 1 | +0.00% | -1.07R | none |
| lab_wide_stop | challenger | +0.00% | -4.25% | 0.0% | 0 | – | – | none |
| lab_calibrated | challenger | +0.00% | -4.25% | 0.0% | 0 | – | – | none |
| lab_usd_cash | challenger | +0.00% | -4.25% | 0.0% | 0 | – | – | none |

## Learning

- Calibration (40 outcomes incl. the test prior): 0%–20% → 4%, 20%–30% → 17%, 30%–40% → 16%, 40%–50% → 35%, 50%–100% → 75%
- Drift (lab): CUSUM 0.0 (alarm below -4.0): no alarm
- Meta-labeling: INSUFFICIENT_DATA  (n=0)

| Challenger vs lab | Days | Trades | Decision | Why |
|---|---:|---:|---|---|
| lab_council | 14 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 14 and 0 |
| lab_no_ev | 14 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 14 and 0 |
| lab_swing | 14 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 14 and 0 |
| lab_atr_target | 14 | 1 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 14 and 1 |
| lab_wide_stop | 14 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 14 and 0 |
| lab_calibrated | 14 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 14 and 0 |
| lab_usd_cash | 14 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 14 and 0 |

## Webull sandbox mirror

- Status: OFF
- set [webull] mirror_enabled = true in config/paper.toml after `webull check`

## Alpaca paper mirror (autonomous, US symbols)

- Status: NO_KEYS

## Webull ticket (manual entry via the Claude connector)

- ENTER: 0 order(s), hash `dd3df50ab738`; see tickets/latest.md

> Paper only. Nothing here is evidence of future profit; promotions need your approval.
