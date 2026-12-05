---
"piros-spellbook": patch
---

`implement-spec`: new `spec run <slug> [--parallel N]`, an orchestrator-free loop that claims, spawns (through `spawn_command`), integrates, and recomputes the frontier on its own, resolving conflicts through an optional `merge_command` and parking anything that needs judgment (rejected report, failed or timed-out implementer, unresolved conflict) while the rest of the graph keeps landing. Exit 4 lists what needs a human; `spec reset <slug> <id>` puts a parked ticket back to ready. Resumes claimed tickets, holds a per-feature lock, and stops its implementers on TERM/INT. Covered by 38 new checks in `tests/spec-runner/run.sh`.
