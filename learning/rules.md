# Lessons (owner-approved)

Lessons the weekly review has learned. A lesson enters this file only through a pull request the owner
merges. Each one says when it applies and links the evidence it came from. A lesson guides what the reviewer
proposes next; it never changes limits, rules or the champion by itself.

Format:

```
## L<n>: <one-line lesson>
Applies when: <scope>
Evidence: <paper-state paths / journal dates / trade ids>, checked <YYYY-MM-DD>
Status: active | superseded by L<m>
```

## L1: Costs, not entries, decide the outcome; the reward:risk gate picks the tightest stops
Applies when: proposing any variant that changes stops, targets, costs or the universe.
Evidence: supervised study of 9,796 point-in-time plans, 2021-03 to 2026-11, all 8 tickers (2026-11-04):
- Before costs, entries are worth about 0R (mean −0.04R gross). After costs, −0.46R.
- US trades lose about 0.78R to the 1.5%-per-side FX assumption (SPY: 1.0R); TSX trades lose 0.11R.
- All candidates have a median stop of 3.2 ATR, but plans passing reward:risk >= 2 have a median of 1.02 ATR,
  so costs eat 0.70R of them (net −0.65R). With a 2-ATR minimum: net −0.13R (90% CI −0.43 to +0.23).
- A model predicting wins reached AUC 0.67 out of sample, mostly by learning cost-in-R. Its top 20% made
  +0.13R, but the 90% CI (−0.05 to +0.31) includes 0. On TSX only (no FX): +0.07R, CI −0.11 to +0.24.
Tested live by `lab_wide_stop`, `lab_atr_target` and `lab_usd_cash`; wait for their gate results. Checked 2026-11-04.
Status: active

## L2: Every extra variant makes a real edge harder to prove
Applies when: proposing anything new.
Evidence: the challenger gate's Bonferroni count covers every variant in `learning/trials.jsonl`, retired ones
included. ATLAS (chrisworsey55/atlas-gic) tried 54 prompt changes and its own summary shows −5.9%. Checked 2026-11-04.
Status: active
