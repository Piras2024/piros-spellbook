---
"piros-spellbook": patch
---

`implement-spec`: `spec run` reads `opencode run --format json` output as well as `claude -p`'s. It sums opencode's `step_finish` events into the same `usage.tsv` row (turns, input, cache, output plus reasoning, cost), uses the measured steps for the turn budget, treats a run that used every allowed step as "hit the turn cap" (opencode exits 0 there), and writes the last step's text to `review.md`. CONTRACT.md gives a working opencode config, with the step cap set from `{turns}` through `OPENCODE_CONFIG_CONTENT`. Covered by 5 new checks.
