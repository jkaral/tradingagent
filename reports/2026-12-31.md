# Paper trading report: 2026-12-31

Run 2027-01-02T03:42:36.480353+00:00 · data snapshot `20270102T034236Z` · SHA-256 `e02bf61ac12e8a34…`

## Needs your attention

- Alpaca paper keys not set: GitHub secret IA_ALPACA_PAPER_KEY_ID is not set (repository Settings → Secrets → Actions)

## Checks

- Clock-guard violations: 0
- No-look-ahead proof (truncate, cut 2026-12-30, 319 messages): identical
- No-look-ahead proof (scramble, cut 2026-12-30, 319 messages): identical

## Variants (paper period to date)

| Variant | Role | Return | VFV (total return) | Max DD | Closed | Win | Expectancy (90% interval) | Next-session orders |
|---|---|---:|---:|---:|---:|---:|---|---|
| champion | champion | +0.00% | -1.90% | 0.0% | 0 | – | – | none |
| lab | lab | +0.00% | -1.90% | 0.0% | 0 | – | – | none |
| lab_council | challenger | +0.00% | -1.90% | 0.0% | 0 | – | – | none |
| lab_no_ev | challenger | -0.03% | -1.90% | 0.0% | 1 | +0.00% | -0.19R | BUY 185 ZAG.TO @ 13.46 |
| lab_swing | challenger | +0.00% | -1.90% | 0.0% | 0 | – | – | none |
| lab_atr_target | challenger | -0.30% | -1.90% | 0.3% | 1 | +0.00% | -1.07R | none |
| lab_wide_stop | challenger | +0.00% | -1.90% | 0.0% | 0 | – | – | none |
| lab_calibrated | challenger | +0.00% | -1.90% | 0.0% | 0 | – | – | none |
| lab_usd_cash | challenger | +0.00% | -1.90% | 0.0% | 0 | – | – | none |

## Learning

- Calibration (40 outcomes incl. the test prior): 0%–20% → 4%, 20%–30% → 17%, 30%–40% → 16%, 40%–50% → 35%, 50%–100% → 75%
- Drift (lab): CUSUM 0.0 (alarm below -4.0): no alarm
- Meta-labeling: INSUFFICIENT_DATA  (n=0)

| Challenger vs lab | Days | Trades | Decision | Why |
|---|---:|---:|---|---|
| lab_council | 40 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 40 and 0 |
| lab_no_ev | 40 | 1 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 40 and 1 |
| lab_swing | 40 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 40 and 0 |
| lab_atr_target | 40 | 1 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 40 and 1 |
| lab_wide_stop | 40 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 40 and 0 |
| lab_calibrated | 40 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 40 and 0 |
| lab_usd_cash | 40 | 0 | INSUFFICIENT_EVIDENCE | need >= 120 days and >= 30 trades; have 40 and 0 |

## Webull sandbox mirror

- Status: OFF
- set [webull] mirror_enabled = true in config/paper.toml after `webull check`

## Alpaca paper mirror (autonomous, US symbols)

- Status: NO_KEYS

## Webull ticket (manual entry via the Claude connector)

- ENTER: 0 order(s), hash `f20e744e9929`; see tickets/latest.md

> Paper only. Nothing here is evidence of future profit; promotions need your approval.
