---
"piros-spellbook": patch
---

`implement-spec`: agents started by the runner (implementers, the merger, the reviewer) no longer inherit its stdin. `claude -p` appends piped stdin to its prompt, so under `spec run` implementers received the rest of the frontier list (stray ticket keys after their brief) and could take lines the fill loop had not read yet, and the reviewer received whatever was piped into `spec run`. Covered by 2 new checks.
