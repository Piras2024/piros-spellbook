---
"piros-spellbook": patch
---

`grilling`: ask one question per turn instead of a numbered round of the whole frontier. Each message ends on a single question with its recommended answer, the AskUserQuestion tool gets one question per call, and the next question is chosen from the frontier recomputed after the user's answer. `grill-me`, `grill-with-docs`, `triage` and `wayfinder` inherit the change; their docs pages and `ask-matt` are re-synced.
