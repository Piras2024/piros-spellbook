---
"piros-spellbook": patch
---

`implement-spec`: `spec run` enforces `max_turns_per_ticket` from the implementer's measured `num_turns` (from `claude -p --output-format json`) instead of the `Turns:` it reports about itself, which becomes optional when a measured count exists. An implementer stopped by `claude -p --max-turns {turns}` (`error_max_turns`) is parked as "hit the turn cap" with its usage recorded, and a merger stopped the same way is named too. The contract documents passing `--max-turns {turns}` so agents stop at the budget instead of spending past it. Covered by 12 new checks in `tests/spec-runner/run.sh`.
