# Status quo (handoff, 2026-11-04)

What has been done, what is still open, and what you need to do to close the gap. Items under
"Flagged decisions" are ones I was not certain were the best choice, so I did not make them for you.

## Done

**Tests on real data** (daily bars to the 2026-11-03 close, $5,000 paper; replay page:
https://claude.ai/artifact/DHZJzsd6irruHzeLQps3zk)
- No rule passed the profit detector in any of 59 monthly re-tests since 2022. The champion held cash:
  0.0% vs VFV +7.9% over 6 months, and 0.0% vs −8.0% in the Feb–Apr 2025 sell-off.
- With the detector bypassed, the council rejected 698 of 698 drafted buys.
- With the council off, 56 trades passed the plan gate: 0 targets hit, expectancy −0.84R to −0.89R, and
  a 100% process score. The rules were followed and the strategy still lost.
- Leakage: 24/24 truncate and scramble proofs identical; 0 clock-guard violations; 0 guardrail violations
  in an independent audit of every trade.

**Fixes made (high confidence)**
- `tzdata` added for Windows; `keyring` for secrets; `secretstore.py` built (it was referenced but missing).
- Trade-plan gate: stop, target, reward:risk >= 2, risk <= 1% per trade, positive expected value
  (new; 23 losing-on-paper plans rejected in the re-run), earnings and liquidity checks.
- Loss-limit pauses no longer block exits (bug).
- FX fee charged on US instruments (1.5% per side, labelled assumption); dividends credited on the
  ex-date; VFV measured as total return.
- Stale docs corrected (loss limits, Webull status, capabilities, README).

**Built**
- `agents/realsim.py`: real-data loader, decision-clock guard, no-look-ahead proofs.
- `agents/tradeplan.py`: plans, gate, exits, process score, calibration, trade metrics.
- `paper/`: daily pipeline, 9 variants, learning (calibration, drift, intervals, challenger gate,
  meta-labeling), Webull sandbox mirror, CLI `invest-agent-paper`.
- `broker/webull.py`: sandbox-only client. Signing matches Webull's documented test vector; production is
  refused in code.
- `config/learning-prior.json`: what the tests taught (stated target chances were too high).
- Rehearsal: a real-data run from 2026-10-01 completed with all checks passing (3 min 10 s).

## Still to be done

| # | Item | Blocked on |
|---|---|---|
| 1 | Connect Webull Canada through the Claude connector, and find out whether it reaches a paper account (the OpenAPI sandbox is not available: Webull Canada issues no API keys) | You (steps below) |
| 1b | `fills record` + read-back, so confirmed Webull fills feed the execution-gap learning | Your answer to step 1 |
| 2 | Daily schedule: built as GitHub Actions (`paper-daily`, weekdays 23:50 UTC); first real cloud run still to confirm | Alpaca keys as GitHub secrets (step 0) |
| 2b | Alpaca paper mirror (autonomous broker fills for SPY, QQQ, AAPL, MSFT) | Built; needs the keys |
| 3 | Months of paper results (challengers need >= 120 days and 30 trades; calibration and meta-labels need 100–200 plans) | Time |
| 4 | Protective stop orders at the broker (OCO or bracket), not only simulated stops | Sandbox access to verify Webull's combo-order behaviour; required before real money |
| 5 | Real earnings calendar (single stocks are blocked until then) | Data source decision (F11) |
| 6 | Real-money path in Canada: connector only, with your confirmation of each order (no unattended automation exists for Webull Canada clients) | Webull's written answer; the graduation checklist |
| 7 | Incremental daily state (today each run replays from start_date; runtime grows by roughly 3 min per paper month) | Not urgent for the first months |
| 8 | Dividends in the tax reserve (it covers trading gains only) | Small change; tax treatment to confirm with your accountant |

## What you need to do

0. **Cloud paper trading (laptop can be off)**, about 10 minutes:
   1. Sign up for a free paper-only account at https://alpaca.markets (email only, no funding).
   2. In the **Paper** dashboard, generate API keys.
   3. On GitHub: `jkaral/tradingagent` → Settings → Secrets and variables → Actions → **New repository
      secret**: `IA_ALPACA_PAPER_KEY_ID` and `IA_ALPACA_PAPER_SECRET_KEY`. Paste them there only, never in chat.
   4. Actions tab → **paper-daily** → Run workflow → `alpaca-check`. It should print the paper account status.
   From then on it runs by itself every weekday evening. Read results on the `paper-state` branch →
   `reports/latest.md`. To stop orders, add the variable `PAPER_KILL` = `1`.

1. **Connect Webull through the Claude connector** (rules and details: `docs/webull_claude_connector.md`):
   1. In Claude, open Settings → Connectors → Webull, and sign in. Set **every account to Non-Trading** for now.
   2. Ask the connected Claude: "List my Webull accounts and their types. Is a paper trading account
      available through this connector?"
   3. If a paper account is available, set only that one to Trading and name it in `config/paper.toml`
      `[tickets] account`. If not, keep everything read-only and paper trading stays internal.
   4. Each evening, if `var/paper/tickets/latest.md` says ENTER, paste its block into a clean order-entry
      conversation and confirm each order in the app.
   Ask support@webull.ca:
   > I have a Webull Securities (Canada) cash account. Can the Claude connector be linked to a paper trading
   > account? Do staged orders always require my confirmation in the app? Are TSX listings supported through
   > the connector? Which client-agreement section covers orders prepared by an AI assistant?
2. **Schedule it:** `invest-agent-paper schedule`, then run the command it prints. The laptop must be on at 18:45.
3. **Each week**, read `var/paper/reports/latest.md`. **Each month**, run the monthly review.
4. **Decide the flagged items** below, at your own pace.

## Flagged decisions (I was not certain, so I did not make them)

| # | Decision | My recommendation | Why I did not just do it |
|---|---|---|---|
| F1 | Redesign the council to judge the trade plan instead of re-checking the edge | Yes; test it as a challenger first | It changes how every trade is approved, so it should be your call |
| F2 | Align timeframes: multi-week rules only, or a shorter plan | Let `lab_swing` decide on paper | Test data was too thin to choose |
| F3 | Target method: 60-day high vs entry + 3 ATR | Let `lab_atr_target` decide | Same |
| F4 | Minimum stop width (1 vs 2 ATR) | Let `lab_wide_stop` decide | Same |
| F5 | Raise the expectancy floor above 0 (e.g. +0.2R) | Keep it at 0 until calibration has 100+ plans | The estimates are not yet trustworthy |
| F6 | A cap on correlated holdings (VFV, SPY, XEQT and QQQ are mostly one bet) | Yes, e.g. 60% of equity in US large caps | The number is a risk preference |
| F7 | Universe: the 8 tickers were picked in 2026 with hindsight | Replace with a rules-based list (e.g. the largest liquid TSX and US ETFs) | It changes what the system trades |
| F8 | FX: the 1.5% per side is an assumption; holding USD would remove it | Check Webull Canada's fee schedule; compare with `lab_usd_cash` | Needs your account facts |
| F9 | Which book the ticket comes from (default `lab`) | Keep `lab` for a paper account: it is play money, and the only way to practise entry and measure execution while the champion holds cash. Never for a real account | Entering trades from a book with no proven edge should be a conscious choice |
| F16 | Connector trading on a real account | Keep real accounts Non-Trading until the graduation checklist passes; even then, every order is confirmed by you | An assistant that can stage orders on real money is a risk you accept, not one to default into |
| F10 | Paper capital $5,000 vs your real $100 | Paper at the amount you will really trade; at $100 the 1% risk rule ($1) blocks almost every trade | It is your money plan |
| F11 | Earnings-calendar source | A free issuer-IR or exchange calendar first; paid only if it pays for itself | Licensing and cost |
| F12 | Data licence: Yahoo's endpoint is unofficial | Fine for personal paper use; a licensed EOD feed before real money | Cost and terms |
| F13 | Where it runs | Decided 2026-11-04: GitHub Actions (cloud). Watch the monthly Actions minutes on a private repo (about 5–20 min per run) | Done |
| F14 | LLM council members (Haiku at the $5,000 milestone) | Only after the deterministic council is redesigned (F1) | Budget, and the hallucination filter is untested with a real model |
| F15 | The $100 daily limit is 2% of $5,000 | Fine for paper; revisit for live | Risk preference |

## Graduation checklist before any real money

- [ ] At least 6 months of paper with no failed leakage check
- [ ] Champion scorecard LOOKS_GOOD against VFV (after costs; no month below −10%; drawdown under 15%)
- [ ] Expectancy 90% interval entirely above 0 over at least 100 completed plans
- [ ] Calibration within about 10 points in every bucket with n >= 100
- [ ] Sandbox execution gap smaller than the model's assumed costs
- [ ] Protective stop orders at the broker (item 4)
- [ ] Webull's written answer on connector use for your Canadian account (item 1 email)
- [ ] Tax professional review (`docs/accountant_checklist.md`)
- [ ] Your explicit go-ahead, recorded in the audit log
