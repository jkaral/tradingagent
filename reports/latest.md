# Paper trading report: 2026-12-23

Run 2026-12-24T03:43:41.133877+00:00 · data snapshot `20261224T034341Z` · SHA-256 `f9dcc2fba37b9530…`

## Needs your attention

- Alpaca paper keys not set: GitHub secret IA_ALPACA_PAPER_KEY_ID is not set (repository Settings → Secrets → Actions)

## Checks

- Clock-guard violations: 0
- No-look-ahead proof (truncate, cut 2026-12-22, 278 messages): identical
- No-look-ahead proof (scramble, cut 2026-12-22, 278 messages): identical

## Variants (paper period to date)

| Variant | Role | Return | VFV (total return) | Max DD | Closed | Win | Expectancy (90% interval) | Next-session orders |
|---|---|---:|---:|---:|---:|---:|---|---|
| champion | champion | +0.00% | -1.12% | 0.0% | 0 | – | – | none |
| lab | lab | +0.00% | -1.12% | 0.0% | 0 | – | – | none |
| lab_council | challenger | +0.00% | -1.12% | 0.0% | 0 | – | – | none |
| lab_no_ev | challenger | -0.03% | -1.12% | 0.0% | 1 | +0.00% | -0.19R | none |
| lab_swing | challenger | +0.00% | -1.12% | 0.0% | 0 | – | – | none |
| lab_atr_target | challenger | -0.30% | -1.12% | 0.3% | 1 | +0.00% | -1.07R | none |
| lab_wide_stop | challenger | +0.00% | -1.12% | 0.0% | 0 | – | – | none |
| lab_calibrated | challenger | +0.00% | -1.12% | 0.0% | 0 | – | – | none |
| lab_usd_cash | challenger | +0.00% | -1.12% | 0.0% | 0 | – | – | none |

## Learning

- Calibration (40 outcomes incl. the test prior): 0%–20% → 4%, 20%–30% → 17%, 30%–40% → 16%, 40%–50% → 35%, 50%–100% → 75%
- Drift (lab): CUSUM 0.0 (alarm below -4.0): no alarm
- Meta-labeling: INSUFFICIENT_DATA  (n=0)

| Challenger vs lab | Days | Trades | Decision | Why |
|---|---:|---:|---|---|
| lab_council | 35 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 35 and 0 |
| lab_no_ev | 35 | 1 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 35 and 1 |
| lab_swing | 35 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 35 and 0 |
| lab_atr_target | 35 | 1 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 35 and 1 |
| lab_wide_stop | 35 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 35 and 0 |
| lab_calibrated | 35 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 35 and 0 |
| lab_usd_cash | 35 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 35 and 0 |

## Webull sandbox mirror

- Status: OFF
- set [webull] mirror_enabled = true in config/paper.toml after `webull check`

## Alpaca paper mirror (autonomous, US symbols)

- Status: NO_KEYS

## Webull ticket (manual entry via the Claude connector)

- ENTER: 0 order(s), hash `4ad646703043`; see tickets/latest.md

> Paper only. Nothing here is evidence of future profit; promotions need your approval.
