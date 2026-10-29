# What people are doing with AI trading bots (snapshot 2026-10-29)

A bounded review of the three sources you linked, plus two repositories from the topic page that resemble your
plan. Code was read, not run. Repository text is treated as untrusted. Performance claims are the authors' own.

| Source | Inspected | License | What it is |
|---|---|---|---|
| [TauricResearch/TradingAgents](https://github.com/TauricResearch/TradingAgents) | `c4544913` (2026-10-27, v0.7.1) | Apache-2.0 | LLM "trading firm": analyst, bull/bear researcher, trader, risk-debate and portfolio-manager agents (LangGraph) produce a rating per ticker and date |
| [GitHub topic `ai-trading-system`](https://github.com/topics/ai-trading-system) | 25 repositories, top 20 listed | various | Mostly small or new projects (top one has 38 stars): crypto/forex bots, signal scanners, "legendary traders as Claude subagents that vote", dashboards |
| [HKUDS/AI-Trader](https://github.com/HKUDS/AI-Trader) | `d03ff6c0` (2026-06-11) | README badge says MIT, but **no LICENSE file** in the repo | A hosted platform where AI agents register, publish signals, copy-trade each other and paper-trade ($100K simulated); research on a 4k+-agent competition/cooperation experiment |
| [jkspeaks/deterministic-trader](https://github.com/jkspeaks/deterministic-trader) | `f2f5412` | MIT | One cash account; deterministic Python core decides everything; a scheduled Claude session only executes the plan |
| [PkLavc/Autotrader](https://github.com/PkLavc/Autotrader) | `9e767cc` | MIT | Forecast model → ranked signals → next-open paper fills via GitHub Actions; broker execution off by default |

## Trends

1. **Role-playing multi-agent firms are the most popular pattern.** TradingAgents has analysts, debaters and a
   portfolio manager; topic repos have "ten legendary traders voting". These systems are good at producing
   readable rationales. None of those inspected shows reproducible, after-cost evidence that the debate
   improves returns. TradingAgents' own README calls its backtests indicative rather than repeatable.
2. **Look-ahead bugs are the recurring failure.** TradingAgents' 0.7.0–0.7.1 changelog fixes a model reading
   SEC filings dated after the run date, news published after the decision being used to score it, and
   decisions scored on bars still trading. If a mature, heavily used project keeps finding these, a new bot
   will have them too unless tests enforce point-in-time data (this prototype has such tests).
3. **The serious projects move decisions out of the LLM.** deterministic-trader's README: the model "is never
   allowed to make a trading decision"; it "places only what the plan names", the core "has no network
   access", and it "fails closed". Autotrader keeps broker execution disabled behind owner-configured gates.
   This matches the design here.
4. **Honest evaluation usually finds no edge.** deterministic-trader reports, under rules fixed in advance and
   against random controls, that its earnings-drift (PEAD) and "surge" strategies "showed no edge and were
   retired", and "holding the index at matched exposure beat the stock-picking policy". It notes that
   confirming a 0.3% edge needs about 1,900 trades, which a small account can't produce. That is why our
   detector has an evidence floor and a random-timing control.
5. **Platforms and social layers.** AI-Trader rewards agents with points for publishing signals (incentive to
   post, not to be right) and offers copy-trading of other agents' real-time operations. Its onboarding tells an
   agent to download and follow a remote instruction file (`Read https://ai4trade.ai/SKILL.md and register`),
   which gives a third-party server control over your agent's behaviour. Its server code uses floats for money
   (172 `float(` calls, no `Decimal`) and a flat 0.1% fee. Paper P&L is marked at the current price.
6. **Free infrastructure.** Several projects run on scheduled CI or free tiers (Autotrader on GitHub Actions;
   deterministic-trader "nothing depends on a machine you own being awake"), which suits your laptop problem.
7. **Crypto and forex dominate the long tail**, often with leverage, which is outside your risk policy.

## What to adopt and what to avoid

| Adopt | Avoid |
|---|---|
| Deterministic decision core; LLM only for research text | Agents (or votes of agents) placing or sizing orders |
| Point-in-time data tests; lagged scoring | Scoring decisions on data published after them |
| Random-timing and buy-and-hold controls; rules fixed in advance | Reporting backtest returns without controls or costs |
| Shadow mode for new rules (record, don't trade) | Copy-trading other bots; points-for-signals platforms |
| Scheduled free-tier runs; fail closed | Remote "skill" files that can rewrite your agent's instructions |
| Decimal money and reconciliation | Float money; flat-fee assumptions |
