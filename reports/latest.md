# Paper trading report: 2026-11-05

Run 2026-11-06T03:42:05.279499+00:00 · data snapshot `20261106T034205Z` · SHA-256 `02e2e2724cd48c78…`

## Needs your attention

- Alpaca paper keys not set: GitHub secret IA_ALPACA_PAPER_KEY_ID is not set (repository Settings → Secrets → Actions)

## Checks

- Clock-guard violations: 0
- No-look-ahead proof (truncate, cut 2026-11-04, 9 messages): identical
- No-look-ahead proof (scramble, cut 2026-11-04, 9 messages): identical

## Variants (paper period to date)

| Variant | Role | Return | VFV (total return) | Max DD | Closed | Win | Expectancy (90% interval) | Next-session orders |
|---|---|---:|---:|---:|---:|---:|---|---|
| champion | champion | +0.00% | -4.04% | 0.0% | 0 | – | – | none |
| lab | lab | +0.00% | -4.04% | 0.0% | 0 | – | – | BUY 3 VFV.TO @ 183.16; BUY 14 XEQT.TO @ 44.05 |
| lab_council | challenger | +0.00% | -4.04% | 0.0% | 0 | – | – | none |
| lab_no_ev | challenger | +0.00% | -4.04% | 0.0% | 0 | – | – | BUY 3 VFV.TO @ 183.16; BUY 14 XEQT.TO @ 44.05 |
| lab_swing | challenger | +0.00% | -4.04% | 0.0% | 0 | – | – | none |
| lab_atr_target | challenger | +0.00% | -4.04% | 0.0% | 0 | – | – | BUY 14 XEQT.TO @ 44.05 |
| lab_wide_stop | challenger | +0.00% | -4.04% | 0.0% | 0 | – | – | BUY 3 VFV.TO @ 183.16; BUY 14 XEQT.TO @ 44.05 |
| lab_calibrated | challenger | +0.00% | -4.04% | 0.0% | 0 | – | – | BUY 3 VFV.TO @ 183.16 |
| lab_usd_cash | challenger | +0.00% | -4.04% | 0.0% | 0 | – | – | BUY 3 VFV.TO @ 183.16; BUY 14 XEQT.TO @ 44.05 |

## Learning

- Calibration (40 outcomes incl. the test prior): 0%–20% → 4%, 20%–30% → 17%, 30%–40% → 16%, 40%–50% → 35%, 50%–100% → 75%
- Drift (lab): CUSUM 0.0 (alarm below -4.0): no alarm
- Meta-labeling: INSUFFICIENT_DATA  (n=0)

| Challenger vs lab | Days | Trades | Decision | Why |
|---|---:|---:|---|---|
| lab_council | – | – | INSUFFICIENT_EVIDENCE | fewer than 3 sessions |
| lab_no_ev | – | – | INSUFFICIENT_EVIDENCE | fewer than 3 sessions |
| lab_swing | – | – | INSUFFICIENT_EVIDENCE | fewer than 3 sessions |
| lab_atr_target | – | – | INSUFFICIENT_EVIDENCE | fewer than 3 sessions |
| lab_wide_stop | – | – | INSUFFICIENT_EVIDENCE | fewer than 3 sessions |
| lab_calibrated | – | – | INSUFFICIENT_EVIDENCE | fewer than 3 sessions |
| lab_usd_cash | – | – | INSUFFICIENT_EVIDENCE | fewer than 3 sessions |

## Webull sandbox mirror

- Status: OFF
- set [webull] mirror_enabled = true in config/paper.toml after `webull check`

## Alpaca paper mirror (autonomous, US symbols)

- Status: NO_KEYS

## Webull ticket (manual entry via the Claude connector)

- ENTER: 2 order(s), hash `4ca2f8b0317e`; see tickets/latest.md

> Paper only. Nothing here is evidence of future profit; promotions need your approval.
