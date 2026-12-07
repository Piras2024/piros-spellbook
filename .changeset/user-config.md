---
"piros-spellbook": patch
---

`implement-spec`: the runner reads a user config, `~/.config/spec-runner/spec-runner.jsonc` (or the file `SPEC_RUNNER_USER_CONFIG` names), after the feature and repo configs. Agent commands and models are set once for every repo; a repo still overrides any key.

`spawn_command` and `merge_command` also take `{slug}` and `{runner}` (the runner script's absolute path), so one implementer command works for every spec and survives plugin updates.
