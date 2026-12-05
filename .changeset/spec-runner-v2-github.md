---
"piros-spellbook": patch
---

`implement-spec`: spec runner contract v2. The runner now drives GitHub issues (sub-issues of the spec issue, through `gh`) as well as local markdown tickets, and fixes four bugs in v1: `integrate` failed once a report existed (reports now live in `.scratch/<slug>/reports/`), ticket branches collided across features (now `ticket/<slug>/<NN>`), a `Turns:` line with two numbers bypassed the budget, and commands failed when run from a worktree. Title-only `Blocked by` edges are refused instead of ignored, `spawn` enforces its wall-clock cap on macOS, and new `brief` and `pr-body` commands print the implementer's pointers and the closing PR body. `to-tickets` writes numbers-only edges and links GitHub tickets to the spec issue. Covered by `tests/spec-runner/run.sh` in CI.
