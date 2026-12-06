---
"piros-spellbook": patch
---

`implement-spec`: `spec run` and `spec review` record each agent's real token usage when its command uses `claude -p ... --output-format json`: turns, fresh input, cache writes, cache reads, output, cost, and time per implementer, merger, and reviewer. `summary.md` gets a token table with totals, `runs/<run>/usage.tsv` keeps the rows for comparing runs, the terminal prints the total, and `events.log` shows cost and turns per implementer. A JSON review is turned back into a readable `review.md` (raw in `review.json`). Numbers are summed in the C locale, which fixes totals on decimal-comma locales such as it_IT; CI now also runs the suite under de_DE. Ticket file names containing spaces are skipped with a warning instead of breaking `spec run`.
