# invest-agent

A personal trading-agent framework for a Canadian investor, run in **paper** mode. Five agents (data
research, strategy builder, risk and compliance, portfolio manager, tax manager) and a bull/bear/chair
council decide end-of-day; every entry needs a trade plan that passes the owner's rules. A daily pipeline
paper-trades on real data, runs shadow variants, learns from the outcomes, and writes a daily order ticket
that a Claude conversation with the **Webull Canada connector** can stage for your confirmation in the app. It also keeps the original manual-proposal tools (holdings import,
reconciliation, policy checks, tax records).

**Start here:** [docs/paper_trading.md](docs/paper_trading.md) (daily pipeline, learning, Webull sandbox)
and [status-quo.md](status-quo.md) (what is done, what is open, what needs you).

> **It does not trade through Wealthsimple.** No authorised third-party integration exists, and Wealthsimple
> expects its platform to be used "without the use of electronic aids (such as APIs, algorithms ...)". See
> [docs/broker_feasibility.md](docs/broker_feasibility.md). Nothing here promises profitability, capital
> protection or any tax outcome. Policy checks are your portfolio rules, **not** CRA tests.

The included configuration is a **hypothetical paper portfolio** of synthetic instruments (exchange `SIM`).
It is not a recommendation.

## Setup
```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest -q          # 100+ unit, integration and property-based tests; synthetic data only
```

## Quick start (hypothetical paper portfolio)
```bash
IA=".venv/bin/invest-agent"; C=examples/paper-config.toml
$IA init
$IA register --config $C
$IA generate-sample-data --out-dir var/sample-data            # SYNTHETIC prices/FX
$IA load-prices --prices var/sample-data/prices.synthetic.parquet --fx var/sample-data/fx.synthetic.csv
$IA import-holdings --config $C --file examples/holdings.sample.csv --as-of 2026-10-23T09:00:00-04:00
$IA review --config $C                                         # writes reports/review-*.md
$IA approve --config $C --proposal PRP-... --hash <hash from report> --approver me
$IA paper-submit --config $C --proposal PRP-...                # PAPER mode only; starts paused, recovers, reconciles
$IA paper-fill --config $C --order ORD-... --quantity 10 --price 20.50
$IA status
$IA backtest --config $C                                       # strategy vs. 3 baselines on SYNTHETIC data
$IA tax-report --config $C --activity examples/activity.sample.csv --account-type paper-nonreg-1=NON_REGISTERED
$IA activity-report --config $C --activity examples/activity.sample.csv --end 2025-12-31 --mean-value 20000
$IA backup --dest backups/state.db && $IA verify-backup --file backups/state.db
$IA kill-switch on
```
For manual mode with a real account: set `mode = "MANUAL"`, export a holdings report from Wealthsimple
yourself, confirm the column mapping (`importers.HoldingsMapping`), and after entering an order in the app
run `record-fill`. Keep real exports in `private/` (git-ignored) or outside the repository.

## Documents
| Document | Contents |
|---|---|
| [docs/broker_feasibility.md](docs/broker_feasibility.md) | What Wealthsimple permits; capability matrix; evidence |
| [docs/tax_considerations.md](docs/tax_considerations.md) | TFSA/FHSA/RRSP/RRIF/non-registered considerations, sources and their status, open questions |
| [docs/accountant_checklist.md](docs/accountant_checklist.md) | One page to bring to a tax professional |
| [docs/architecture.md](docs/architecture.md) | Components, schemas, state machine, execution protocol, strategy, backtest |
| [docs/prior_art.md](docs/prior_art.md) | Bounded review of 9 projects; lessons adopted and rejected |
| [docs/runbook.md](docs/runbook.md) | Kill switch, crash recovery, frozen orders, mismatches, backups |
| [docs/capabilities.md](docs/capabilities.md) | Implemented / simulated / unsupported / blocked |
| [docs/dependencies.md](docs/dependencies.md) | Pinned versions and licenses |
| [docs/active_trading_plan.md](docs/active_trading_plan.md) | Webull verification status, cloud/data cost-benefit, strategy evidence, staged plan |
| [docs/tax_implications_automated_trading.pdf](docs/tax_implications_automated_trading.pdf) | Tax implications of automated trading (PDF) |
| [docs/multi_agent_prototype.md](docs/multi_agent_prototype.md) | Five-agent paper prototype and the profit detector |
| [docs/webull_setup.md](docs/webull_setup.md) | Step-by-step Webull Canada account and API access, email template |
| [docs/learning_from_mistakes.md](docs/learning_from_mistakes.md) | Research: how trading systems learn from mistakes, and the planned learning loop |
| [docs/hermes_integration.md](docs/hermes_integration.md) | Hermes Agent assessment and the safe integration point |
| [docs/architecture_layers.md](docs/architecture_layers.md) | Your five-layer architecture mapped to the code: exists / add / defer |
| [docs/ai_trading_landscape.md](docs/ai_trading_landscape.md) | What current AI trading-bot projects do (Oct 2026) |
| [docs/paper_trading.md](docs/paper_trading.md) | Daily paper pipeline, how the system learns, Webull sandbox setup |
| [docs/webull_claude_connector.md](docs/webull_claude_connector.md) | Webull Canada via the Claude connector: rules and next steps |
| [status-quo.md](status-quo.md) | Handoff: done, open, and the steps that need you |
| [docs/samples/](docs/samples/) | Sample review, backtest, tax and activity reports (hypothetical) |

## Security notes
- No credentials are requested or stored. Never put passwords, MFA codes, your SIN or account numbers in
  config, exports or prompts.
- Keys go in the OS keychain (`secretstore.py`; `invest-agent-paper secrets set NAME`). The research module
  cannot import secrets, policy, approvals, execution or broker code (enforced by tests).
- `.gitignore` excludes databases, `var/`, `reports/`, `backups/`, `private/` and typical export filenames.

## Limitations
Holdings-export column names are unverified. There is no real market-data vendor. Corporate actions are not
yet applied to the live ledger. The backtest uses synthetic data, so results show the mechanics, not
evidence of performance. See [docs/capabilities.md](docs/capabilities.md).
