# Paper trading report: 2026-12-11

Run 2026-12-12T12:30:02.949185+00:00 · data snapshot `20261212T123002Z` · SHA-256 `d7fb8df06ec50f11…`

## Needs your attention

- Alpaca paper keys not set: GitHub secret IA_ALPACA_PAPER_KEY_ID is not set (repository Settings → Secrets → Actions)

## Checks

- Clock-guard violations: 0
- No-look-ahead proof (truncate, cut 2026-12-10, 223 messages): identical
- No-look-ahead proof (scramble, cut 2026-12-10, 223 messages): identical

## Variants (paper period to date)

| Variant | Role | Return | VFV (total return) | Max DD | Closed | Win | Expectancy (90% interval) | Next-session orders |
|---|---|---:|---:|---:|---:|---:|---|---|
| champion | champion | +0.00% | -5.24% | 0.0% | 0 | – | – | none |
| lab | lab | +0.00% | -5.24% | 0.0% | 0 | – | – | none |
| lab_council | challenger | +0.00% | -5.24% | 0.0% | 0 | – | – | none |
| lab_no_ev | challenger | -0.03% | -5.24% | 0.0% | 1 | +0.00% | -0.19R | none |
| lab_swing | challenger | +0.00% | -5.24% | 0.0% | 0 | – | – | none |
| lab_atr_target | challenger | -0.30% | -5.24% | 0.3% | 1 | +0.00% | -1.07R | none |
| lab_wide_stop | challenger | +0.00% | -5.24% | 0.0% | 0 | – | – | none |
| lab_calibrated | challenger | +0.00% | -5.24% | 0.0% | 0 | – | – | none |
| lab_usd_cash | challenger | +0.00% | -5.24% | 0.0% | 0 | – | – | none |

## Learning

- Calibration (40 outcomes incl. the test prior): 0%–20% → 4%, 20%–30% → 17%, 30%–40% → 16%, 40%–50% → 35%, 50%–100% → 75%
- Drift (lab): CUSUM 0.0 (alarm below -4.0): no alarm
- Meta-labeling: INSUFFICIENT_DATA  (n=0)

| Challenger vs lab | Days | Trades | Decision | Why |
|---|---:|---:|---|---|
| lab_council | 27 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 27 and 0 |
| lab_no_ev | 27 | 1 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 27 and 1 |
| lab_swing | 27 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 27 and 0 |
| lab_atr_target | 27 | 1 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 27 and 1 |
| lab_wide_stop | 27 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 27 and 0 |
| lab_calibrated | 27 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 27 and 0 |
| lab_usd_cash | 27 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 27 and 0 |

## Webull sandbox mirror

- Status: OFF
- set [webull] mirror_enabled = true in config/paper.toml after `webull check`

## Alpaca paper mirror (autonomous, US symbols)

- Status: NO_KEYS

## Webull ticket (manual entry via the Claude connector)

- ENTER: 0 order(s), hash `a4b31117c938`; see tickets/latest.md

> Paper only. Nothing here is evidence of future profit; promotions need your approval.
