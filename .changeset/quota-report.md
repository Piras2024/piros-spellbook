---
"piros-spellbook": patch
---

`implement-spec`: new `quota_command` config key. `spec run` runs it at its start and end and reports what the run used of each `label: number` quota it prints (for example a gateway's daily and monthly allowance) in a "Quota" table in `summary.md` and on one terminal line; a failing command is reported, never fatal. Config values may now contain `//` (a URL): comments are only stripped outside strings. Covered by 6 new checks.
