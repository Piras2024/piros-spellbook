---
"piros-spellbook": patch
---

`implement-spec`: a `"preset"` config key loads a config shipped with the skill, read after the feature, repo and user configs. The first preset, `opencode`, holds the implementer, merger, reviewer and fixer commands for `opencode run`, so a user config can be just the models and command fixes arrive with plugin updates. An unknown preset stops the runner and lists the shipped ones. Covered by 7 new checks.
