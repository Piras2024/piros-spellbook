# Global ground rules

## Session economics (measured 2026-12-04: probes on this provider)

- Prefix cache survives ~60s idle fully, then expires progressively
  between ~2 and ~10 min; after that only the first ~19k tokens stay
  cached. A 5-minute pause in a 130k-token session re-sent 131k tokens
  at full price. Therefore: when work will pause more than ~2 minutes,
  write a short handoff file and start a new session instead of
  resuming the old one.
- Don't reopen a long session "just to check something": read the
  tracker/handoff files directly instead. That's ~10k tokens vs a
  100k+ full-price re-send.
- Orchestrator work (specs, sweeps, wayfinding) runs through the
  spec-runner pattern: fresh subagent per ticket, enforced budgets, the
  orchestrator only claims/integrates/prunes.

## Tool output discipline

- Use the smallest command that answers the question: `wc -l` before
  `cat`; `tail -N`/`head -N` before full dumps; `grep -m`/`cut`/`uniq -c`
  before raw listings.
- Never stream whole CSVs, logs, or .ipynb JSON into context: for
  notebooks use `jupyter nbconvert --to script` and read only relevant
  cells; pipe large outputs through sort/uniq summaries or write to a
  file and sample it.

## Git hooks: never bypass a blocked commit

- If a git hook (pre-commit or otherwise) fails, or reports a missing
  config, STOP and ask the user before attempting any workaround. The
  permission rules already route the known bypasses through an explicit
  prompt (`PRE_COMMIT_ALLOW_NO_CONFIG`, `--no-verify`, `core.hooksPath`
  overrides, `pre-commit uninstall`): treat that prompt as the decision
  point and don't reach for an equivalent variant of the same bypass.
- First diagnose and report: which hook fired, what it says, and why the
  commit can't proceed as-is. The right fix is usually the code or the
  config, not the bypass.

## Tests: no hardcoded contracts

- Don't pin API surfaces in tests (exact tool/route/endpoint lists,
  exact sets of exported names, snapshot of signatures). The source of
  truth is the code (decorators, registries); duplicating it in a test
  makes every addition a test edit and confuses scaffold users.
- Tests should assert behavior and invariants instead (e.g. "every
  advertised tool has a description", "endpoint X responds Y").
- If a contract snapshot in a test seems genuinely needed, flag it to
  the user before writing it and keep the expected data in one
  clearly-named place, never scattered across asserts.
