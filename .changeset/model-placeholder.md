---
"piros-spellbook": patch
---

`implement-spec`: new `{model}` placeholder for `spawn_command`, `merge_command` and `review_command`, filled from the new `model` config key (with optional `merge_model` and `review_model`), so switching models is one line. `spec run` stops before starting an agent when a command uses `{model}` and no model is set. `usage.tsv` gains a `model` column (the configured model, else the models `claude -p` reports) and the summary's token table shows it. Covered by 5 new checks.
