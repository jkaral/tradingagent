# Learning loop report (SYNTHETIC data, shadow only)

> Champion = current parameters. Challengers come from post-mortems of losing trades and run on the same data without trading. Nothing is applied automatically.

## Champion scorecard vs VFV (synthetic stand-in): **NOT_YET_MEASURABLE**

- beats benchmark after costs: PASS: +13.1%/yr vs +12.1%/yr (34 months) (limit > benchmark over >= 6 months)
- no month worse than limit: PASS: worst month -3.4% (limit > -10%)
- drawdown within limit: PASS: 6.1% (limit < 15%)
- live matches paper: n/a: no live period yet (limit gap < 5%/yr)

## Post-mortems of losing trades (4)

By cause: {'VARIANCE': 4}

| Instrument | Held | P&L | Cause | Lesson | Proposed challenger |
|---|---|---:|---|---|---|
| HYP-TREND | 2024-05-27 to 2024-05-31 | -25.84 | VARIANCE | loss within normal range for this volatility: nothing to learn | - |
| HYP-TREND | 2024-12-19 to 2025-01-06 | -33.57 | VARIANCE | loss within normal range for this volatility: nothing to learn | - |
| HYP-TREND | 2025-02-20 to 2025-02-28 | -16.85 | VARIANCE | loss within normal range for this volatility: nothing to learn | - |
| HYP-TREND | 2026-06-19 to 2026-06-26 | -20.34 | VARIANCE | loss within normal range for this volatility: nothing to learn | - |

## Challengers (2; significance adjusted for all of them)

| Challenger | Days | Trades | Champion | Challenger | p adj. | Scorecard | Decision | Why |
|---|---:|---:|---:|---:|---:|---|---|---|
| research.earnings_window_days=5.0 (external) | 722 | 31 | +41.2% | +44.7% | 0.323 | NOT_YET_MEASURABLE | **KEEP_CHAMPION** | not significant after adjusting for 2 challengers (p_adj=0.323) |
| council.approve_margin=1.5 (external) | 722 | 27 | +41.2% | +35.4% | 1.000 | LOOKS_BAD | **KEEP_CHAMPION** | does not beat the champion on average; not significant after adjusting for 2 challengers (p_adj=1.000); fails the success criteria (VFV benchmark, monthly loss, drawdown) |
