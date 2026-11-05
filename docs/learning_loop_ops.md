# Learning loop: how the system improves without fitting itself to noise

```
weekday 23:50 UTC   paper-daily (GitHub Actions)   every variant trades on paper, results -> paper-state
Saturday 14:00 UTC  weekly-review (GitHub Actions)  no-AI report from the journals ($0) -> review/<date> PR
when it says so     you run /weekly-review          Claude's four-role review and variant proposals (your plan)
you                 read the PR                     merge, edit or close; nothing changes without you
```

## The parts

| Part | Where | Who can change it |
|---|---|---|
| Daily paper run, 9+ variants, calibration, drift, challenger gate | `src/invest_agent/paper/` | owner |
| Variants (new paper experiments) | `src/invest_agent/paper/variants.py` | weekly review proposes; owner merges |
| Every variant ever tried (sets the Bonferroni count) | `learning/trials.jsonl`, append-only | weekly review appends; owner merges |
| Approved lessons | `learning/rules.md` | weekly review proposes; owner merges |
| Already-reviewed results | `learning/reviewed.md` | weekly review |
| Weekly reports | `docs/reviews/` | weekly review |
| The reviewer's instructions | `docs/weekly_review_prompt.md` | owner only |
| Guardrail tests | `tests/test_protected_paths.py` | owner only |

## What is enforced, and how

- **CI on every PR** (`.github/workflows/pr-checks.yml`): runs the tests. For `review/*` and `claude/*`
  branches it also fails if the PR touches anything outside the allow-list, edits an existing test, or
  rewrites `trials.jsonl` instead of appending.
- **On every test run**: champion and lab are pinned; challengers are capped at 12; a new variant may not
  raise risk per trade above 1%, lower reward:risk below 2, lower the liquidity floor, remove the expectancy
  check, tighten stops below the base minimum, or change cost assumptions; every live variant must be
  registered in `trials.jsonl`.
- **Promotion** to champion: only via the challenger gate (>= 120 days, >= 30 trades, significant after
  correcting for every registered variant, no LOOKS_BAD scorecard) AND your explicit approval as a new
  version. The reviewer cannot promote anything.
- **Not enforced yet:** merging. Branch protection and CODEOWNERS on a private repo need GitHub Pro. Until
  then, the rule is yours: never merge a PR whose `pr-checks` is red, and read every agent PR before merging.

## Your weekly routine (about 10 minutes)

1. Open the `review/<date>` PR. Read "Needs a judgement call" first.
2. If it says a Claude review is needed: open Claude Code in the repo on `main` and type `/weekly-review`.
3. Check `pr-checks` is green, then merge (records the review) or close.

Costs: $0. The report is plain Python on GitHub Actions' free minutes; the Claude review runs on your Claude
plan, not the API. No PR means no new paper results.

## One-time setup

1. Settings → Actions → General → Workflow permissions → tick "Allow GitHub Actions to create and approve pull
   requests" (needed to open the PR; this repo has no review rules for it to approve against).
2. Actions → weekly-review → Run workflow, to test it once.

## Stopping it

- Pause the reviewer: Actions → weekly-review → "..." → Disable workflow.
- Stop paper orders: set the repository variable `PAPER_KILL` = `1`.
