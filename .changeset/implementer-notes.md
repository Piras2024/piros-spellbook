---
"piros-spellbook": patch
---

`implement-spec`: implementer reports take an optional `Notes:` line for anything a reviewer should know (a doubt about the ticket or spec, a surprising result). Every non-`None` `Notes:` and `Deviations:` is surfaced: `spec run` prints them in its closing summary, the new `spec notes <slug>` lists them, and `spec pr-body` adds a "Notes from implementers" section. Found in a real `spec run` where an implementer flagged a flawed ticket only in its log.
