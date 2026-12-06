---
"piros-spellbook": patch
---

`implement-spec`: the default `max_turns_per_ticket` is now 40 (was 50), calibrated on a real six-ticket `spec run` with `claude -p` agents, where implementers took 6 to 26 measured turns and mergers 4 to 15. CONTRACT.md explains how to calibrate it from the `turns` column of `usage.tsv`.
