# Paper trading: the daily pipeline, how it learns, and the Webull sandbox

Paper only. Nothing in this pipeline can place a real-money order: the Webull adapter refuses the
production host, and the internal book is a simulation.

## What happens every weekday (after 18:30 Toronto time)

```
 download EOD data ──► replay every variant from start_date ──► checks ──► learning ──► Webull sandbox ──► report
 (new hashed snapshot)   (decisions only from data known       (clock guard,  (calibration,   (mirror one variant's
                          at each 18:30 decision)               no-look-ahead  drift, interval, US orders; reconcile
                                                                proof, fresh   challengers,    yesterday's fills)
                                                                data)          meta-labels)
```

* **Data:** raw Yahoo daily bars (not dividend-adjusted), dividends, and Bank of Canada USD/CAD. Each run's
  snapshot is in a new `var/paper/data/<UTC time>/` directory with SHA-256 hashes, so every decision can be
  traced to the exact bytes used.
* **Decisions:** the paper book is a deterministic replay from `start_date`, so there is no hidden state to
  corrupt. The FX fee (1.5% per side, an assumption) and dividends are included; VFV is measured as a
  total return.
* **Checks:** 0 clock-guard violations, plus a truncate and scramble proof on the previous session. If any
  check fails, the sandbox mirror stops and the report says so at the top.
* **Report:** `var/paper/reports/<date>.md` (and `latest.md`); the full record is in `var/paper/journal/<date>.json`.

## Running in the cloud (GitHub Actions; the laptop can be off)

`.github/workflows/paper-daily.yml` runs the daily cycle at 23:50 UTC Monday–Friday (18:50 Toronto in
winter, 19:50 in summer). It installs the project, runs the tests (no orders if they fail), restores the
learning history and journal from the `paper-state` branch, runs `invest-agent-paper run`, and commits the
new state back to `paper-state`. Reports are at `paper-state` → `reports/latest.md` on GitHub; each day's
data snapshot is kept as a 30-day download on the run's page.

| Setting (repository Settings → Secrets and variables → Actions) | Purpose |
|---|---|
| Secret `IA_ALPACA_PAPER_KEY_ID` | Alpaca **paper** key ID |
| Secret `IA_ALPACA_PAPER_SECRET_KEY` | Alpaca **paper** secret key |
| Variable `PAPER_KILL` = `1` | Kill switch: decisions and learning continue, no Alpaca orders |

Without the secrets the run still decides and learns, and the report says `NO_KEYS`. Run it by hand from
the Actions tab → paper-daily → Run workflow (choose `alpaca-check` for a read-only account check).

### Alpaca paper mirror (autonomous)

Alpaca's paper API accepts orders with no confirmation step, so the `lab` book's US orders (SPY, QQQ,
AAPL, MSFT) are placed automatically every evening as DAY limit orders for the next session. The mirror
reconciles the previous orders first, places only the difference from the model's target positions, and
never places the same order twice. Paper fills are Alpaca's simulation against real quotes (no market
impact, slippage or queue position), which gives an independent check of the model's fill assumptions.
The live host `api.alpaca.markets` is refused in code. TSX instruments stay on the internal simulator.

## Commands (Windows, from the repository folder)

```
uv venv --python 3.13 .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\invest-agent-paper run              # the daily cycle
.venv\Scripts\invest-agent-paper report           # print the latest report
.venv\Scripts\invest-agent-paper schedule         # prints the Task Scheduler command for 18:45 on weekdays
.venv\Scripts\invest-agent-paper kill on          # stop sandbox orders (decisions and learning continue)
```

## The variants (all run daily on the same data; nothing is applied automatically)

| Variant | What it tests |
|---|---|
| `champion` | The approved system: detector, council, trade-plan gate. Holds cash until a rule passes the detector |
| `lab` | Produces paper trades so the plan, its probabilities and execution can be measured (detector bypassed, council off) |
| `lab_council` | Does the council add value once trades exist? |
| `lab_no_ev` | Control: the lab without the positive-expectancy rule |
| `lab_swing` | Signal and plan timeframes aligned: multi-week rules only |
| `lab_atr_target` | Target at entry + 3 ATR, minimum stop 1.5 ATR (no pullback bias) |
| `lab_wide_stop` | Stops at least 2 ATR away |
| `lab_calibrated` | Uses the learned, point-in-time probabilities |
| `lab_usd_cash` | As lab, with US trades paid from a USD balance (no conversion fee) |

## How the system learns from paper trading

Research basis: champion/challenger testing; probability calibration with Beta-binomial shrinkage;
CUSUM change detection (Page, 1954); bootstrap intervals; meta-labeling (López de Prado, *Advances in
Financial Machine Learning*, ch. 3); multiple-testing control (Bonferroni here; Deflated Sharpe, Bailey and
López de Prado, 2014). The earlier review is in `docs/learning_from_mistakes.md`.

| Method | What it learns | Status |
|---|---|---|
| Trade journal and post-mortems | Why each losing trade lost (data, execution, process, event, regime, or just variance) | Running |
| Calibration | Whether "35% chance of target" really happens 35% of the time. Seeded with the 40 real-data test outcomes (0 targets hit), so it starts sceptical | Running; tables dated, used only for later decisions |
| Expectancy with a 90% interval | Average gain per trade in R, and whether the whole interval is above zero | Running |
| Drift alarm (CUSUM) | Plans that keep doing worse than their own estimates | Running; alarms in the report |
| Champion/challenger gate | Whether a variant is really better: at least 120 days and 30 trades, significance adjusted for every variant, VFV scorecard | Running; promotion is a recommendation for you |
| Execution gap | Webull sandbox fills vs model fills: slippage and unfilled rate | Runs once the mirror is on |
| Meta-labeling | Which plans tend to fail, from the plan's own numbers, tested on purged walk-forward folds | Waits for 200 completed plans |
| LLM reflection, prompt evolution (Hermes/GEPA), reinforcement learning, fine-tuning | Not used. Budget is $0, and they need far more data; see status-quo.md | Not built, on purpose |

What never happens automatically: changing limits, rules, sizes, the universe or the champion.

### Using the paper months well
1. **Weekly:** read `latest.md`. Anything under "Needs your attention" (a drift alarm, a failed check, a
   promotion candidate) is the only thing that needs action.
2. **Monthly:** run the `monthly-review` skill. Write down any change you want, then add it as a new
   variant; don't edit the champion.
3. **Promote** a variant only when the gate says PROMOTION_CANDIDATE **and** you agree. That makes a new
   champion version, and its paper clock restarts.
4. **Real money** only after the graduation checklist in `status-quo.md` is met.

## Webull link

**Webull Canada does not issue API keys.** The link is the Claude connector: the pipeline writes a daily
order ticket (`var/paper/tickets/latest.md`), a Claude conversation with the Webull connector stages
exactly those orders, and you confirm each one in the Webull app. Rules and next steps:
[webull_claude_connector.md](webull_claude_connector.md).

### OpenAPI sandbox (on hold: US accounts only)

Verified from Webull's developer docs (2026-11-04): test environment `api.sandbox.webull.com`, region
`us`, US stocks and ETFs only; sandbox Trading API applications are approved automatically. The request
signing is implemented and tested against Webull's documented example. Not confirmed: Canada support, and
the exact response field names (they are checked on your first `webull check`).

Steps that need you (about 15 minutes):
1. Sign in at https://www.webull.com/center#openApiManagement, open **My Application**, choose
   **Using OpenAPI service in Paper Trading** / Sandbox, and apply for the **Sandbox Trading API**
   (approved automatically within minutes). If your Webull Canada login is not accepted there, email
   trading.api@webull-us.com and support@webull.ca (template in `status-quo.md`).
2. Open **API Keys Management → Generate Key**. Keep the page open.
3. Store the keys in your Windows keychain. The input is hidden; never paste keys into chat or files:
   ```
   .venv\Scripts\invest-agent-paper secrets set webull.sandbox.app_key
   .venv\Scripts\invest-agent-paper secrets set webull.sandbox.app_secret
   ```
4. Run the read-only check. It lists sandbox accounts, reads balance and positions, and saves the raw
   responses in `var/paper/webull-raw/`:
   ```
   .venv\Scripts\invest-agent-paper webull check
   ```
5. In `config/paper.toml` under `[webull]`, set `account_id`, then `fields_confirmed = true` and
   `mirror_enabled = true`.
6. The next `run` reconciles and places the mirror variant's US orders as DAY limit orders. Re-running a day
   never doubles an order. `kill on` stops it.
