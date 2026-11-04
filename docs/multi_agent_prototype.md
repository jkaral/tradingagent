# Five-agent prototype with profit detection (paper only)

Run it: `invest-agent agents-demo --capital 50` (ordinary synthetic data) or
`invest-agent agents-demo --capital 2000 --planted-edge` (adds a synthetic trending instrument).
Samples: [docs/samples/agents-demo-50cad.md](samples/agents-demo-50cad.md),
[docs/samples/agents-demo-planted-2000cad.md](samples/agents-demo-planted-2000cad.md).
Code: `src/invest_agent/agents/` (`edge.py`, `signals.py`, `team.py`, `demo.py`); tests: `tests/test_agents.py`.

## The agents

| Agent | Does | Cannot |
|---|---|---|
| **Data research** | Builds a point-in-time brief per instrument (price, 20-day return and volatility, staleness). Raises **caution flags** for stale data, abnormal moves, and earnings or Fed days in the next session (only if the date was known in advance). Optional LLM "readers" can add caution, but only when *k* readers agree | Create a trade; see the broker; read data published after the decision time |
| **Strategy builder** | Runs each candidate rule (`tsmom_60`, `reversal_1d`, `breakout_20`) on each instrument and sends every result to the **profit detector** monthly, using only data known at the time. Rules that pass emit paper signals; the rest run in **shadow** (recorded, never traded) | Fit parameters to the future; hide how many rules it tried |
| **Risk and compliance** | Blocks active strategies outside a **non-registered** account (your TFSA risk), kill switch, pauses (daily loss limit, drawdown), new entries under caution flags (exits are always allowed), penny stocks. Pre-trade: whole shares for CAD stocks, no shorting, no margin, max position size, max orders per day, no buy and sell of one stock the same day (wash-trade guard) | Be overridden by any agent or LLM |
| **Portfolio manager** | Equal-weights the approved longs, capped per position. Sizes in whole shares from capital minus the tax reserve. Sets limit prices | Spend the tax reserve; skip the risk check |
| **Tax manager** | Tracks average-cost realized P&L. At month end runs the `tax_reserve` estimate (2026 federal parameters plus your provincial rate, business-income treatment, 25% floor) and **earmarks** the reserve, which the portfolio manager then cannot spend | Move money; file anything |

The orchestrator runs one cycle per trading day: a decision after the close, paper fills at the next open. A
limit order fills only if the open plus costs is inside the limit, so some orders go unfilled, as in real
markets. Every message is logged to a `.log.jsonl` file, so you can read exactly why each agent did what it did.

## The decision council (`council.py`): who makes the final call

The **neutral chair** makes the final call on every drafted order, after hearing a **bull** (optimist) and a
**bear** (pessimist). All three see the same *evidence packet* for the instrument: edge statistics from the
strategy builder, price and volatility and caution flags from data research, size and costs from the
portfolio manager, the tax reserve from the tax manager, and the account drawdown.

- Each argument must **cite evidence ids with their exact values**; the chair discards any that don't match
  (hallucination filter).
- Buy: approved at full size when the bull case clearly outweighs the bear case, **shrunk** when it only
  modestly does, **rejected** otherwise. Ties go to "do nothing".
- Sell proposed by a tested rule: always passes; reducing risk is never blocked.
- Holding: if the bear case dominates, the chair may **suggest selling**; a strong bull case never becomes a
  new buy. The council cannot create buys or enlarge orders, and risk and compliance still has the last word.
- Members are deterministic by default. `LLMCouncilMember` can replace one once there's a budget, under the same
  schema and filter.

Measured effect on the planted-trend test ($2,000): without the council, +53.6% with an 8.2% worst drawdown;
with it, +41.2% with a 6.1% worst drawdown. The council traded some return for less risk. Whether it adds value
must be judged on your own criteria, in paper trading, before anything else.

## Profit detection: how a strategy earns the right to trade (`edge.py`)

A strategy is a **candidate** only if all of these hold, measured on after-cost returns with a one-day lag:
1. **Enough evidence:** at least 250 days and 30 position changes; otherwise `INSUFFICIENT_EVIDENCE`.
2. **Profitable after costs**, significant after **multiple-testing correction**. Trying 12 rules means each
   must clear a bar 12 times higher; otherwise one rule passes by luck.
3. **Better than random timing:** the same number of days invested, placed at random 300 times, rarely
   matches it. This catches "strategies" that are really just buy-and-hold.
4. **Holds up later:** positive in both the first 70% and the last 30% of the history.

The detector is tested both ways:
- **No false discoveries on noise:** 40 random strategies on random-walk data produce at most one candidate.
  In the sample run, all 9 rules on the ordinary synthetic instruments were rejected and the agents stayed
  in cash. That is the correct answer for data with no edge.
- **Finds a real effect:** on a planted, alternating trend, `tsmom_60` and `breakout_20` pass (adjusted
  p < 0.001; random timing beaten 99.7% of the time), while `reversal_1d` is rejected.
- **No look-ahead:** changing future prices never changes a past signal.

A CANDIDATE_EDGE verdict means "allowed to paper-trade under observation". It does not mean the strategy will
make money. The planted trend is artificial; real markets offer far weaker and decaying effects.

## Starting capital (same data, same rules, council on)

| Start capital | End equity | Return | Worst drawdown | Paper trades | Days unable to afford 1 share |
|---:|---:|---:|---:|---:|---:|
| 50 | 50.00 | +0.0% | 0.0% | 0 | 333 |
| 200 | 267.83 | +33.9% | 4.5% | 27 | 0 |
| 500 | 682.14 | +36.4% | 5.4% | 27 | 0 |
| 2000 | 2823.10 | +41.2% | 6.1% | 27 | 0 |

On the planted trend, $50 never traded: the portfolio manager couldn't afford one whole share on 333 days. At $200
and above it traded normally. Higher capital earned a somewhat higher % because whole-share rounding wastes less
of it, not because the agent was smarter.

## What the $50 run shows
- With whole-share rules for CAD stocks and a 50% maximum per position, $50 often **cannot buy one share** of a
  $25–50 stock. The portfolio manager reports this rather than breaking the rules. US fractional shares
  could change that; that's for a later version.
- At current income, the tax manager estimates $0 federal tax but still earmarks 25% of realized gains (your
  buffer).

## Not built yet (deliberately)
- A Webull adapter (waiting on written permission; see `docs/active_trading_plan.md`).
- Real data and event-calendar loaders: the calendar here is **synthetic**, and real dates must come from
  issuers and federalreserve.gov.
- LLM readers: the interface and consensus rule exist, but the budget is $0.
- Loss limits are set in `config/owner-profile.toml` (2026-10-30): daily, the smaller of $100 or 10% of
  start-of-day equity; monthly, 10%. The trade-plan gate (`agents/tradeplan.py`) and real-data runs
  (`agents/realsim.py`, `docs/paper_trading.md`) were added on 2026-11-04.
