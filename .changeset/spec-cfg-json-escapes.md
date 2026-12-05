---
"piros-spellbook": patch
---

`implement-spec`: the spec runner's config reader now undoes JSON string escapes (`\"`, `\\`), so a `spawn_command` or `merge_command` with quoted arguments (like the `claude -p "..."` example) reaches the shell as written instead of being split apart.
