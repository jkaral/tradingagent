---
name: monthly-review
description: Run the monthly review of the trading agent - scorecard vs VFV, post-mortems, challengers, tax set-aside, milestones - and report results without changing anything live. Use when the owner asks for a monthly review, status of performance, or "how did the agent do".
---

# Monthly review (read-only)

Work in the repository root. Never place orders, change limits, or edit `config/owner-profile.toml` during a review.

1. **Data first.** Confirm the period's real data is loaded. If only synthetic data exists, say so in the first line
   of the report: results on synthetic data are not evidence.
2. **Scorecard vs VFV.** Run the success criteria (`scorecard.py`, criteria in `[success_criteria]` of the owner
   profile). Report each criterion as PASS / FAIL / n/a with measured values. Deposits never count as returns.
3. **Loss limits.** Report any day or month that hit the daily limit (smaller of $100 and 10%) or the 10% monthly limit.
4. **Learning loop.** Run `invest-agent learning-loop` (or its live equivalent). Summarise post-mortem causes.
   VARIANCE teaches nothing; PROCESS means a bug fix, not a strategy change. List challengers and their gate decisions.
   A PROMOTION_CANDIDATE is only a recommendation: ask the owner to approve a new parameter version.
5. **Tax.** Run `invest-agent tax-reserve --profile config/owner-profile.toml ...` and report the set-aside
   change and any instalment warning.
6. **Milestones.** Run `invest-agent milestones --equity ... --deposits ...` and relay any notification verbatim.
7. **Report** in plain language: what happened, what (if anything) needs the owner's decision, and what will not
   change automatically. Never promise profit.
