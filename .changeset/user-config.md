---
"piros-spellbook": patch
---

`implement-spec`: the runner reads a user config, `~/.config/spec-runner/spec-runner.jsonc` (or the file `SPEC_RUNNER_USER_CONFIG` names), after the feature and repo configs. Agent commands and models are set once for every repo; a repo still overrides any key.
