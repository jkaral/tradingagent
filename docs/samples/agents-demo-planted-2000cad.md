# Multi-agent paper simulation (capital 2000 CAD, planted test trend)

> SYNTHETIC DATA, PAPER ONLY. Demonstrates how the agents interact and how the profit detector behaves; it is not evidence that any strategy will make money.

- Start cash: 2000 CAD; end equity: 3072.87 CAD (change 1072.87)
- Paper trades: 30; realized P&L: 849.16 CAD; tax reserve held: 97.77 CAD
- Risk blocks by reason: {'NEW_ENTRY_BLOCKED': 25}

## Profit detector verdicts (latest monthly re-test)

| Strategy:instrument | Verdict | Days | Trades | Net ann. | B&H ann. | p adj. | p random | Why |
|---|---|---:|---:|---:|---:|---:|---:|---|
| breakout_20:HYP-TREND | **CANDIDATE_EDGE** | 1223 | 85 | +21.2% | +17.4% | 0.000 | 0.003 | passes all tests: paper-trade only, keep monitoring; not evidence of future profit |
| tsmom_60:HYP-TREND | **CANDIDATE_EDGE** | 1223 | 67 | +27.5% | +17.4% | 0.000 | 0.003 | passes all tests: paper-trade only, keep monitoring; not evidence of future profit |
| breakout_20:HYP-CA-BOND | **NO_EDGE** | 1223 | 92 | -0.2% | +2.2% | 1.000 | 0.821 | mean daily return after costs is not positive; not significant after adjusting for 12 strategies tried (p_adj=1.000); random timing did as well 82% of the time; not positive in both discovery and confirmation periods |
| breakout_20:HYP-CA-EQ | **NO_EDGE** | 1223 | 89 | +3.5% | +1.5% | 1.000 | 0.189 | not significant after adjusting for 12 strategies tried (p_adj=1.000); random timing did as well 19% of the time |
| breakout_20:HYP-INTL-EQ | **NO_EDGE** | 1223 | 122 | +0.5% | +20.6% | 1.000 | 0.960 | not significant after adjusting for 12 strategies tried (p_adj=1.000); random timing did as well 96% of the time; not positive in both discovery and confirmation periods |
| reversal_1d:HYP-CA-BOND | **NO_EDGE** | 1223 | 130 | -2.2% | +2.2% | 1.000 | 1.000 | mean daily return after costs is not positive; not significant after adjusting for 12 strategies tried (p_adj=1.000); random timing did as well 100% of the time; not positive in both discovery and confirmation periods |
| reversal_1d:HYP-CA-EQ | **NO_EDGE** | 1223 | 152 | -2.9% | +1.5% | 1.000 | 0.944 | mean daily return after costs is not positive; not significant after adjusting for 12 strategies tried (p_adj=1.000); random timing did as well 94% of the time; not positive in both discovery and confirmation periods |
| reversal_1d:HYP-INTL-EQ | **NO_EDGE** | 1223 | 110 | -0.5% | +20.6% | 1.000 | 0.804 | mean daily return after costs is not positive; not significant after adjusting for 12 strategies tried (p_adj=1.000); random timing did as well 80% of the time; not positive in both discovery and confirmation periods |
| reversal_1d:HYP-TREND | **NO_EDGE** | 1223 | 142 | -5.1% | +17.4% | 1.000 | 1.000 | mean daily return after costs is not positive; not significant after adjusting for 12 strategies tried (p_adj=1.000); random timing did as well 100% of the time; not positive in both discovery and confirmation periods |
| tsmom_60:HYP-CA-BOND | **NO_EDGE** | 1223 | 113 | -1.3% | +2.2% | 1.000 | 0.983 | mean daily return after costs is not positive; not significant after adjusting for 12 strategies tried (p_adj=1.000); random timing did as well 98% of the time; not positive in both discovery and confirmation periods |
| tsmom_60:HYP-CA-EQ | **NO_EDGE** | 1223 | 73 | +4.1% | +1.5% | 1.000 | 0.183 | not significant after adjusting for 12 strategies tried (p_adj=1.000); random timing did as well 18% of the time |
| tsmom_60:HYP-INTL-EQ | **NO_EDGE** | 1223 | 111 | +7.3% | +20.6% | 1.000 | 0.914 | not significant after adjusting for 12 strategies tried (p_adj=1.000); random timing did as well 91% of the time; not positive in both discovery and confirmation periods |

## Tax manager (monthly set-aside)

| Month | YTD realized | Est. tax | Reserve | Set aside |
|---|---:|---:|---:|---:|
| 2024-01 | 0.00 | 0.00 | 0.00 | 0.00 |
| 2024-02 | 0.00 | 0.00 | 0.00 | 0.00 |
| 2024-03 | 0.00 | 0.00 | 0.00 | 0.00 |
| 2024-04 | 41.13 | 2.08 | 10.28 | 10.28 |
| 2024-05 | 47.58 | 2.40 | 11.90 | 1.62 |
| 2024-06 | 47.58 | 2.40 | 11.90 | 0.00 |
| 2024-07 | 47.58 | 2.40 | 11.90 | 0.00 |
| 2024-08 | 47.58 | 2.40 | 11.90 | 0.00 |
| 2024-09 | 47.58 | 2.40 | 11.90 | 0.00 |
| 2024-10 | 47.58 | 2.40 | 11.90 | 0.00 |
| 2024-11 | 47.58 | 2.40 | 11.90 | 0.00 |
| 2024-12 | 534.89 | 27.01 | 133.72 | 121.82 |
| 2025-01 | -56.54 | 0.00 | 0.00 | 0.00 |
| 2025-02 | -79.91 | 0.00 | 0.00 | 0.00 |
| 2025-03 | -78.68 | 0.00 | 0.00 | 0.00 |
| 2025-04 | -78.68 | 0.00 | 0.00 | 0.00 |
| 2025-05 | -76.81 | 0.00 | 0.00 | 0.00 |
| 2025-06 | -76.81 | 0.00 | 0.00 | 0.00 |
| 2025-07 | -76.81 | 0.00 | 0.00 | 0.00 |
| 2025-08 | -76.81 | 0.00 | 0.00 | 0.00 |
| 2025-09 | -76.81 | 0.00 | 0.00 | 0.00 |
| 2025-10 | -76.81 | 0.00 | 0.00 | 0.00 |
| 2025-11 | -76.81 | 0.00 | 0.00 | 0.00 |
| 2025-12 | -76.81 | 0.00 | 0.00 | 0.00 |
| 2026-01 | 120.61 | 6.09 | 30.15 | 30.15 |
| 2026-02 | 120.61 | 6.09 | 30.15 | 0.00 |
| 2026-03 | 120.61 | 6.09 | 30.15 | 0.00 |
| 2026-04 | 120.61 | 6.09 | 30.15 | 0.00 |
| 2026-05 | 120.61 | 6.09 | 30.15 | 0.00 |
| 2026-06 | 383.33 | 19.36 | 95.83 | 65.68 |
| 2026-07 | 391.09 | 19.75 | 97.77 | 1.94 |
| 2026-08 | 391.09 | 19.75 | 97.77 | 0.00 |
| 2026-09 | 391.09 | 19.75 | 97.77 | 0.00 |

## Sample of the agents' message log

- `2024-04-01` **DataResearch** → ResearchBrief: {'caution': {}, 'events_next_session': [], 'llm': ['no LLM readers configured (budget $0)']}
- `2024-04-01` **StrategyBuilder** → Signals: [{'strategy': 'breakout_20', 'instrument_id': 'HYP-TREND', 'exposure': 1.0, 'mode': 'LIVE_PAPER'}]
- `2024-04-01` **RiskCompliance** → SignalDecisions: [{'instrument_id': 'HYP-TREND', 'strategy': 'breakout_20', 'outcome': <Outcome.ALLOW: 'ALLOW'>, 'reasons': []}]
- `2024-04-01` **PortfolioManager** → Orders: [{'instrument_id': 'HYP-TREND', 'side': <Side.BUY: 'BUY'>, 'quantity': Decimal('45'), 'limit_price': Decimal('22.22'), 'reason': 'edge-tested signal: long'}]
- `2024-04-01` **RiskCompliance** → PreTradeCheck: {'approved': 1, 'notes': ['NOTE: daily loss limit not set; required before any live use']}
- `2024-04-02` **Execution** → Unfilled: BUY HYP-TREND open 22.2 vs limit 22.22
- `2024-04-30` **TaxManager** → MonthlySetAside: {'month': '2024-04', 'ytd_realized': '41.13', 'estimated_tax': '2.08', 'reserve': '10.28', 'set_aside_now': '10.28', 'notes': ['PROVINCE_UNKNOWN: provincial rate is your assumption only', 'FLOOR_APPLIED: reserving 0.25 of taxable trading income (your buffer)', 'BELOW_BASIC_PERSONAL_AMOUNT: no federal tax estimated at this income level; still report it']}
