# How trading systems "learn from mistakes" (research, 2026-10-30)

A bounded review of published approaches, and how each maps onto this project.

## What people are doing

| Approach | What it is | Evidence and caveats | Fit for this project now |
|---|---|---|---|
| **LLM reflection memory** | After outcomes are known, the agent writes "lessons" and retrieves them in later decisions. FinMem uses layered memory with immediate and extended reflection ([arXiv 2311.13743](https://arxiv.org/abs/2311.13743)). FinAgent adds low- and high-level reflection on past trades and retrieves similar episodes into the prompt ([arXiv 2402.18485](https://arxiv.org/abs/2402.18485), [KDD'24 PDF](https://personal.ntu.edu.sg/boan/papers/KDD24_FinAgent.pdf)). TradingAgents settles each decision after its holding period and feeds a one-paragraph reflection back to the portfolio manager (repo README) | Results are mostly backtests in papers; LLM backtests can be contaminated by what the model already "knows". Surveys: [Ding et al.](https://arxiv.org/abs/2408.06361), [Agentic Quantitative Trading survey](https://arxiv.org/pdf/2608.31041) | **Later, as notes only.** Lessons may inform the research agent and council *arguments*, never sizes or limits |
| **Fine-tuning / RL on outcomes** | Train the model itself on trading rewards. Trading-R1 (Tauric Research et al.) uses supervised then reinforcement fine-tuning on a 100k-sample corpus, with volatility-adjusted rewards, and reports better risk-adjusted returns than baseline models on six equities and ETFs ([arXiv 2509.11420](https://arxiv.org/abs/2509.11420)) | Needs large datasets, compute and careful out-of-sample design; one paper's backtest is not live evidence | **Not now.** Hundreds of thousands of examples and a budget are prerequisites |
| **Meta-labeling** | A second model learns *when the primary signal is likely to fail*, and gates or sizes trades accordingly (López de Prado, *Advances in Financial Machine Learning*, ch. 3; [Hudson & Thames](https://hudsonthames.org/does-meta-labeling-add-to-signal-efficacy/)) | Its value is debated: "having a meta model correctly sizing the trades is as difficult as generating the right signals" ([QuantConnect forum](https://www.quantconnect.com/forum/discussion/14706/why-meta-labeling-is-not-a-silver-bullet/)). Needs purged, embargoed validation | **Later** (hundreds of closed trades). This is the most direct form of "learning from my losing trades" |
| **Champion / challenger** | Run rule or parameter variants beside the live ("champion") rule; promote a challenger only if it wins on pre-set tests ([overview](https://metricgate.com/blogs/champion-challenger-model-testing/)) | If the market changes mid-test, both arms change, so drift monitoring must run alongside | **Yes, now:** this project already has shadow mode |
| **Overfitting controls on any "improvement"** | Deflated Sharpe Ratio corrects for how many variants you tried ([Bailey & López de Prado, SSRN 2460551](https://papers.ssrn.com/abstract=2460551)). Probability of Backtest Overfitting measures how often the in-sample winner underperforms out of sample ([SSRN 2326253](https://papers.ssrn.com/abstract=2326253); [tools](https://www.davidhbailey.com/dhbpapers/overfit-tools-at.pdf)) | Learning from mistakes means trying variants, and trying variants is exactly what creates false discoveries | **Yes:** the profit detector already corrects for the number of rules tried; add PBO when variants multiply |
| **Drift monitoring (live vs backtest)** | Watch whether live results drift from what testing predicted. Across 215 strategies, median Sharpe fell from 1.20 in backtests to 0.31 live ([summary](https://alphaarchitect.com/beware-of-backtest-overfitting/)). Error-series detectors such as ADDM flag regime change ([QuantInsti](https://blog.quantinsti.com/autoregressive-drift-detection-method/)) | Separate execution problems from true decay first; small accounts need time to gather enough samples | **Yes:** the scorecard's "live matches paper" criterion is the first version |

## The core problem: luck vs mistake

A losing trade is not necessarily a mistake, and a winning trade is not proof of skill. Learning from every
loss teaches the system noise. As deterministic-trader notes, confirming even a 0.3% edge takes about 1,900
trades. So the loop must first classify *why* a trade lost.

## Proposed learning loop for this project

1. **Trade journal (exists):** every decision stores its evidence packet, council arguments, risk checks,
   fills and outcome (agent log, audit chain, reflection log).
2. **Mistake taxonomy (to build):** each closed trade gets a cause, assigned by rules rather than by an LLM's
   opinion:
   - `DATA`: stale or wrong data;
   - `EXECUTION`: slippage beyond the model, unfilled or partial;
   - `PROCESS`: a rule or limit was bypassed or misconfigured;
   - `EVENT`: news or earnings gap;
   - `REGIME`: the edge statistics have decayed since entry;
   - `VARIANCE`: the loss is within the expected distribution, so no lesson.

   Only the first four produce fixes; `REGIME` triggers review; `VARIANCE` teaches nothing.
3. **Fixes as challengers:** a fix becomes a *new versioned variant* (rule parameter, council weight, filter)
   that runs in shadow next to the champion. It is never an edit to the live rule.
4. **Promotion gate:** a challenger replaces the champion only after a minimum sample, if it beats the
   champion after costs with multiple-testing correction (deflated Sharpe or this project's detector), meets
   the success criteria, and you approve the new version.
5. **Drift watch:** live vs paper comparison monthly (scorecard criterion 4). Persistent gaps pause trading and
   flag the strategy for review.
6. **Later, with data:** meta-labeling on closed trades; LLM reflection notes as research input; fine-tuning
   only with a large dataset and a budget.

What never happens automatically: changing limits, sizes, prompts or model weights in the live system.
