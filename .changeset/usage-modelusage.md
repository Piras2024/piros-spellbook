---
"piros-spellbook": patch
---

`implement-spec`: token usage is read from `modelUsage` (summed over every model) when present. A `claude -p` session started as a slash command, such as a `/code-review` reviewer, reports zeros in the top-level `usage` block, so the reviewer row showed $0.19 with 0 tokens; it now shows the real numbers.
