---
"piros-spellbook": patch
---

`implement-spec`: `spec run` now writes its whole result to `.scratch/<slug>/runs/<run>/summary.md` (result, tickets landed, what needs a human and why, implementers' notes, review status, next step) and prints its path last. A new optional `review_command` runs once after a run where every ticket landed (skip with `--no-review`), in a throwaway worktree at the integration tip so it can never change the branch; its stdout becomes `review.md`. Findings are not fixed automatically, so there is no review/fix loop. `spec review <slug>` runs the review on demand. New placeholders `{spec}`, `{base}`, `{integration_branch}`, `{review}`; the contract now says to quote placeholders, since GitHub's `#N` values start a shell comment when unquoted.
