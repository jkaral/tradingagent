# Prior-art review (bounded)

**Scope:** nine public projects. Four were inspected in depth by reading their source and tests in shallow
clones; one partially; four were checked for metadata only. Inspected 2026-10-23. This is not a review of
every trading agent. These are research candidates, **not endorsements or dependencies**. No code from them
is copied into this project. Repository text was treated as untrusted, and nothing was installed or executed.

## Landscape

| Project | Inspected commit (date) | License | Maintenance | Depth |
|---|---|---|---|---|
| [TauricResearch/TradingAgents](https://github.com/TauricResearch/TradingAgents) | `e8f5503e` (2026-10-16) | Apache-2.0 | Active | Source + tests |
| [virattt/ai-hedge-fund](https://github.com/virattt/ai-hedge-fund) | `4e1657dd` (2026-10-19) | MIT | Active | Source + tests |
| [QuantConnect/Lean](https://github.com/QuantConnect/Lean) | `f3d841e6` (2026-10-21) | Apache-2.0 | Active | Sparse: orders, fills, transaction handlers |
| [freqtrade/freqtrade](https://github.com/freqtrade/freqtrade) | `12e0878f` (2026-10-23) | GPL-3.0 | Active | Source + tests (crypto-focused) |
| [pmorissette/bt](https://github.com/pmorissette/bt) | `28608cb3` (2026-10-23) | MIT | Active | Partial: rebalancing algos |
| [nautechsystems/nautilus_trader](https://github.com/nautechsystems/nautilus_trader) | `7b3ed05d` (2026-10-23) | LGPL-3.0 | Active | Metadata only |
| [stefan-jansen/zipline-reloaded](https://github.com/stefan-jansen/zipline-reloaded) | `cf649ac0` (2026-10-17) | Apache-2.0 | Active | Metadata only |
| [mementum/backtrader](https://github.com/mementum/backtrader) | `b853d7c9` (2023-04-19) | GPL-3.0 | Inactive since 2023 | Metadata only |
| [polakowo/vectorbt](https://github.com/polakowo/vectorbt) | `8e30b8ce` (2026-10-23) | Apache-2.0 + Commons Clause | Active | Metadata only |

**Reuse obligations.** Apache-2.0 and MIT permit reuse with attribution and notice; Apache-2.0 also carries
patent terms and requires stating changes. GPL-3.0 (freqtrade, backtrader) would bring copyleft obligations
if its code were incorporated, so only ideas are taken. LGPL-3.0 has obligations on modification and linking.
The Commons Clause restricts selling the software.

## In-depth notes

### TradingAgents (multi-agent LLM research framework)
- **Architecture:** a LangGraph graph of LLM "analyst", "researcher", "risk debator", "trader" and
  "portfolio manager" agents (`tradingagents/agents/*`). Data vendors (Yahoo, Alpha Vantage, SEC EDGAR, FRED,
  Reddit, StockTwits, Polymarket) live behind `dataflows/`. Pydantic schemas cover structured outputs
  (`agents/schemas.py`: `TraderProposal`, `PortfolioDecision`).
- **Research vs execution:** research only. Its output is a rating or decision with a free-text rationale. No
  broker execution was found. Prices in schemas are `float`.
- **Backtesting:** `backtest.py` runs the graph per (ticker, date) "cell" and scores direction/alpha over a
  holding period. Its own report says text feeds are not archived and there is "one model sampling per cell",
  so results are "indicative rather than repeatable". The README says live news and social sources reflect
  "now" even for historical dates. That is a look-ahead and contamination risk on top of the model's own
  training knowledge.
- **Persistence:** LangGraph SQLite checkpoints per ticker, with deterministic thread IDs that include a
  graph-shape signature. Resumable sweeps skip completed cells.
- **Tests:** about 89 test files, focused on CLI, providers, date boundaries and checkpoint resume.
- **Security:** API keys come from environment variables; an optional ChatGPT sign-in token is stored in
  the home directory. Untrusted web and social text flows into prompts.
- **Performance evidence:** cites an arXiv paper. The README explicitly says backtest results are not
  guaranteed to match published figures. No independently reproducible evidence was found.
- **Adopt:** deterministic run IDs and resumable work; explicit statements about non-reproducibility.
- **Reject:** persona debates as a decision mechanism; LLM-chosen ratings driving trades; historical "backtests"
  with present-day news or model knowledge; float prices.

### ai-hedge-fund (educational LLM hedge-fund simulator)
- **Architecture:** a pipeline from LLM signals to portfolio construction to deterministic risk clamps to
  broker (`hedge_fund/risk/limits.py`, `brokers/`). README: "educational ... not intended for real trading".
- **Risk controls (good):** `apply_limits` is deterministic and audited (`ClampEvent`). Removed exposure goes
  to cash and is never redistributed, so "the risk stage cannot increase positions". Limits are validated as
  finite.
- **Execution / backtest assumptions:** `SimBroker` "fills every order completely, exactly at the order's
  reference price". Slippage and costs are "a declared future addition". Margin is not modelled and cash may
  go negative. Money is `float`.
- **Persistence:** `PaperBroker` keeps a JSON book written atomically, held separately from the ledger so that
  reconciliation "means something". It refuses to trade on a mismatched book until someone looks.
- **Tests:** about 38 test files colocated with modules (risk limits, sim/paper broker, backtesting, TUI).
- **Adopt:** two independent books plus reconciliation before trading; clamps that only shrink; one audit
  record per limit firing; atomic writes.
- **Reject:** complete fills at reference price; floats for money; LLM signals as the source of positions.

### QuantConnect Lean (C# engine)
- **Order model:** a rich order/ticket model with `CancelPendingOrders` that tracks cancel-pending orders
  and *falls back to the prior status* if a cancel fails (`Engine/TransactionHandlers`). Buying-power
  checks run before placement (`HasSufficientBuyingPowerForOrders`).
- **Fill assumptions:** `EquityFillModel` will not fill on stale data, but a limit buy fills the *entire*
  quantity at the limit price whenever the bar's low is below it (open price if it gapped favourably). That is
  optimistic for illiquid instruments and is the exact assumption this project rejects.
- **Adopt:** cancel requests are not cancellations; buying-power checks are part of order validation;
  no fills on stale data; explicit order-event history.
- **Reject (for this use):** full fills on a high/low cross; using the full engine. It is a large C#/Docker
  stack, disproportionate for a single-user monthly rebalancer.

### freqtrade (crypto bot; engineering lessons only)
- **Persistence and recovery:** SQLAlchemy models for trades and orders. At startup,
  `startup_update_open_orders()` re-fetches every open order from the exchange. If lookup fails and the order
  is older than five days, it is **assumed fully cancelled**. Monetary columns are `Float`. Migrations are
  hand-written (`persistence/migrations.py`).
- **Risk controls:** "protections" plugins (`MaxDrawdown`, `StoplossGuard`, `CooldownPeriod`) lock trading
  after adverse conditions. Dry-run mode is strongly recommended in the README.
- **Validation tooling:** `optimize/analysis/lookahead.py` and `recursive.py` actively test strategies for
  look-ahead and recursive-indicator bias. That is valuable.
- **Tests:** about 104 test files.
- **Adopt:** reconcile open orders at every startup; global protections that *pause* rather than act;
  automated look-ahead checks (here, a spy price book in tests).
- **Reject:** assuming an unresolvable order is cancelled (we freeze it for review instead); floats for
  money; high-frequency, indicator-driven, leveraged crypto strategies; hyperoptimisation of parameters.

### bt (Python rebalancing backtester; partial)
- Algo-stack design (`RunMonthly`, `WeighTarget`, `Rebalance`) is a clean expression of calendar rebalancing.
  It is float- and pandas-based and supports integer positions optionally.
- **Adopt:** composable schedule-then-weigh-then-rebalance structure as a mental model for the baselines.
- **Reject:** relying on it for accounting (no Decimal money, no reservations or approvals).

## Lessons adopted in this project
1. **Deterministic authority boundary:** the LLM can write notes; only deterministic code sizes orders and
   only you approve them (from ai-hedge-fund's clamps, made stricter).
2. **Two books plus reconciliation before trading;** restart paused until they agree (ai-hedge-fund, freqtrade).
3. **Cancel ≠ cancelled; unknown ≠ cancelled.** CANCEL_PENDING and FROZEN_FOR_REVIEW states (Lean, and
   freqtrade as a counter-example).
4. **Conservative fills:** no fill on an intraday cross alone; volume-capped partial fills (Lean as a counter-example).
5. **Look-ahead tests** built into the test suite (freqtrade's idea).
6. **Reproducibility:** content hashes on observations and proposals; deterministic synthetic data.

## Approaches rejected
Persona debates, sentiment or news-reactive trading, reinforcement learning, hyper-parameter optimisation,
leverage, intraday trading, and any claim of profitability. None is compatible with a low-turnover,
capital-preservation objective without reproducible after-cost evidence, and none was found.
