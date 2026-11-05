---
name: weekly-review
description: Run the weekly learning-loop review of the paper results (Diagnostician, Researcher, Skeptic, Lead) and prepare at most one review/<date> branch for the owner to commit and push. Use when the owner says "weekly review", "/weekly-review", or asks what the paper results taught us this week.
---

# Weekly review (run by the owner in Claude Code)

Follow `docs/weekly_review_prompt.md` exactly, with these changes for a local run:

1. Start from an up-to-date `main` with a clean working tree. If the tree is dirty, stop and say so.
2. Read `paper-state` with `git fetch origin paper-state` and `git show origin/paper-state:<path>`; never check
   it out or push to it.
3. Use a scratch virtual environment outside the repo for `quantstats`; do not install into `.venv`.
4. Make the changes on a new local branch `review/<YYYY-MM-DD>` and run
   `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -m "not slow"`.
5. **Do not commit, push or open the PR yourself** (commits are signed with the owner's passphrase-protected
   key). Stage the files with `git add <paths>`, then end with exactly these commands for the owner to run in
   their own terminal, with the title and summary filled in:

   ```
   cd C:\Users\jkara\tradingagent
   git commit -m "Weekly review <date>: <one-line summary>"
   git push -u origin review/<date>
   gh pr create --base main --head review/<date> --title "Weekly review <date>: <summary>" --body-file docs/reviews/<date>.md
   ```

6. If there are no new paper results, make no branch and say: "No new paper results since <sha>."
