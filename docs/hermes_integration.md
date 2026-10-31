# Integrating Hermes Agent for improvement (assessment, 2026-10-31)

## What it is
- **[Hermes Agent](https://github.com/nousresearch/hermes-agent)** (Nous Research, MIT): a general-purpose,
  self-improving agent. It keeps memory, **creates skills after complex tasks and refines them during use**,
  searches past sessions, runs on a schedule, and works with many model providers.
- **[hermes-agent-self-evolution](https://github.com/NousResearch/hermes-agent-self-evolution)** (MIT; one
  AGPL-3 component used only as an external CLI): uses DSPy + GEPA to evolve skills and prompts from execution
  traces. It costs about $2–10 per optimisation run and requires that "all changes go through human review,
  never direct commit". Only phase 1 (skill files) is implemented; the rest is planned.

## How it fits, and what it must never do

| Role | Verdict |
|---|---|
| **Challenger proposer:** read the decision log and post-mortems, suggest parameter variants | **Fits.** Proposals enter through `challengers.validate_external` (allow-list, safe ranges, no extra fields) and face the same shadow test and promotion gate as any other challenger |
| **Prompt/skill optimiser for LLM council members (GEPA-style)** | **Fits later,** once an LLM council exists and has a budget. Each evolved prompt is a challenger version tested in shadow, then approved by you |
| **Research assistant** (summaries of filings, news) | Possible, under the same rules as `research.py`: untrusted output, caution flags only |
| **Placing or approving orders, holding broker keys, editing limits** | **Never.** Its autonomous skill self-modification conflicts with "no automatic changes to the live system" |
| **Running on the same machine as broker credentials** | **No.** Keep it in a separate container or account with no access to the keychain or the trading database |

## Why it isn't installed now
1. The budget is $0 and it needs a model provider. Optimisation runs cost money.
2. There is nothing to optimise yet: no LLM council members, no live trades, no real post-mortems.
3. It is a large third-party system (40+ tools, shell access). It needs its own security review before it gets
   near this project.

## When to revisit
At the $5,000 milestone, when the Haiku council member is being evaluated: use self-evolution to propose
council-prompt variants, and run each as a challenger. Measure the cost of each optimisation run against the
0.5%-of-equity model budget.

## Integration point already built
`invest-agent learning-loop --propose PARAM=VALUE` and `challengers.validate_external()` accept proposals from any
outside optimiser (Hermes, GEPA or you), reject anything outside the allow-list, and route the rest through shadow
testing with multiple-testing correction. Promotion is a recommendation that needs your approval.
