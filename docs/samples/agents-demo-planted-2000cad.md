# Multi-agent paper simulation (capital 2000 CAD, planted test trend)

> SYNTHETIC DATA, PAPER ONLY. Demonstrates how the agents interact and how the profit detector behaves; it is not evidence that any strategy will make money.

- Start cash: 2000 CAD; end equity: 2823.10 CAD (change 823.10); worst drawdown 6.1%
- Paper trades: 27; realized P&L: 619.13 CAD; tax reserve held: 68.55 CAD
- Risk blocks by reason: {'NEW_ENTRY_BLOCKED': 25}
- Council verdicts: {'RESIZE': 22, 'PASS_THROUGH': 24, 'APPROVE': 2}; arguments discarded by the hallucination filter: 0
- Days the portfolio manager could not afford one share of a signalled stock: 0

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
| 2024-04 | 30.85 | 1.56 | 7.71 | 7.71 |
| 2024-05 | 34.44 | 1.74 | 8.61 | 0.90 |
| 2024-06 | 34.44 | 1.74 | 8.61 | 0.00 |
| 2024-07 | 34.44 | 1.74 | 8.61 | 0.00 |
| 2024-08 | 34.44 | 1.74 | 8.61 | 0.00 |
| 2024-09 | 34.44 | 1.74 | 8.61 | 0.00 |
| 2024-10 | 34.44 | 1.74 | 8.61 | 0.00 |
| 2024-11 | 34.44 | 1.74 | 8.61 | 0.00 |
| 2024-12 | 393.51 | 19.87 | 98.38 | 89.77 |
| 2025-01 | -33.57 | 0.00 | 0.00 | 0.00 |
| 2025-02 | -50.42 | 0.00 | 0.00 | 0.00 |
| 2025-03 | -49.53 | 0.00 | 0.00 | 0.00 |
| 2025-04 | -49.53 | 0.00 | 0.00 | 0.00 |
| 2025-05 | -48.58 | 0.00 | 0.00 | 0.00 |
| 2025-06 | -48.58 | 0.00 | 0.00 | 0.00 |
| 2025-07 | -48.58 | 0.00 | 0.00 | 0.00 |
| 2025-08 | -48.58 | 0.00 | 0.00 | 0.00 |
| 2025-09 | -48.58 | 0.00 | 0.00 | 0.00 |
| 2025-10 | -48.58 | 0.00 | 0.00 | 0.00 |
| 2025-11 | -48.58 | 0.00 | 0.00 | 0.00 |
| 2025-12 | -48.58 | 0.00 | 0.00 | 0.00 |
| 2026-01 | 86.89 | 4.39 | 21.72 | 21.72 |
| 2026-02 | 86.89 | 4.39 | 21.72 | 0.00 |
| 2026-03 | 86.89 | 4.39 | 21.72 | 0.00 |
| 2026-04 | 86.89 | 4.39 | 21.72 | 0.00 |
| 2026-05 | 86.89 | 4.39 | 21.72 | 0.00 |
| 2026-06 | 269.55 | 13.61 | 67.39 | 45.67 |
| 2026-07 | 274.20 | 13.85 | 68.55 | 1.16 |
| 2026-08 | 274.20 | 13.85 | 68.55 | 0.00 |
| 2026-09 | 274.20 | 13.85 | 68.55 | 0.00 |

## Reflection (suggestions only; never applied automatically)

- only 13 closed trades: too few to learn from (need 20); no changes suggested

## Sample of the agents' message log

- `2024-04-01` **DataResearch** → ResearchBrief: {'caution': {}, 'events_next_session': [], 'llm': ['no LLM readers configured (budget $0)']}
- `2024-04-01` **StrategyBuilder** → Signals: [{'strategy': 'breakout_20', 'instrument_id': 'HYP-TREND', 'exposure': 1.0, 'mode': 'LIVE_PAPER'}]
- `2024-04-01` **RiskCompliance** → SignalDecisions: [{'instrument_id': 'HYP-TREND', 'strategy': 'breakout_20', 'outcome': <Outcome.ALLOW: 'ALLOW'>, 'reasons': []}]
- `2024-04-01` **PortfolioManager** → Orders: [{'instrument_id': 'HYP-TREND', 'side': <Side.BUY: 'BUY'>, 'quantity': Decimal('33'), 'limit_price': Decimal('22.22'), 'reason': 'edge-tested signal: long; council resized'}]
- `2024-04-01` **Council** → Decision: {'instrument': 'HYP-TREND', 'drafted': 'BUY', 'verdict': 'RESIZE', 'size_fraction': 0.75, 'bull': 3.0, 'bear': 1.25, 'rationale': 'net case 1.75; size 75% of the drafted order', 'discarded': [], 'arguments': ['bull/FOR: the rule passed the profit detector', 'bull/FOR: beats random timing in more than 99% of trials', 'bull/FOR: after-cost return exceeds buy-and-hold by more than 5 pts a year', 'bul
- `2024-04-01` **RiskCompliance** → PreTradeCheck: {'approved': 1, 'notes': ['NOTE: daily loss limit not set; required before any live use']}
- `2024-04-03` **Council** → Decision: {'instrument': 'HYP-TREND', 'drafted': 'BUY', 'verdict': 'RESIZE', 'size_fraction': 0.75, 'bull': 3.0, 'bear': 1.25, 'rationale': 'net case 1.75; size 75% of the drafted order', 'discarded': [], 'arguments': ['bull/FOR: the rule passed the profit detector', 'bull/FOR: beats random timing in more than 99% of trials', 'bull/FOR: after-cost return exceeds buy-and-hold by more than 5 pts a year', 'bul
- `2024-04-02` **Execution** → Unfilled: BUY HYP-TREND open 22.2 vs limit 22.22
- `2024-04-30` **TaxManager** → MonthlySetAside: {'month': '2024-04', 'ytd_realized': '30.85', 'estimated_tax': '1.56', 'reserve': '7.71', 'set_aside_now': '7.71', 'notes': ['PROVINCE_UNKNOWN: provincial rate is your assumption only', 'FLOOR_APPLIED: reserving 0.25 of taxable trading income (your buffer)', 'BELOW_BASIC_PERSONAL_AMOUNT: no federal tax estimated at this income level; still report it']}
