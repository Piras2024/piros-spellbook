# Spec runner contract

contract-version: 1

This contract defines the interface between three parties:

1. **Ticket authors** (`/to-tickets`, `/wayfinder`, humans) — write markdown
   files with a few structured lines.
2. **The runner** (`scripts/spec`) — a state machine that reads only those
   structured lines and owns branches, worktrees, merges, budgets, and
   status transitions.
3. **Agents** (implementers, mergers, reviewers, orchestrator) — do the
   judgment work the runner cannot.

The runner never reads or interprets ticket bodies beyond the structured
lines below. All semantics live in markdown; all state transitions live in
the runner. That separation is what keeps both general.

## File layout

```
.scratch/<feature-slug>/
  spec.md                    the spec (prose, never parsed by the runner)
  issues/
    <NN>-<slug>.md           one ticket per file, numbered from 01
    <NN>-<slug>-report.md    implementer's report, written next to its ticket
  spec-runner.jsonc          optional per-repo config (see below)
```

Worktrees live under the path configured by `worktree_dir`
(default `.spec-worktrees/<feature-slug>/`); the runner adds that path to
`.git/info/exclude` (local, untracked). The integration worktree
(`_integration`) is reused across merges; ticket worktrees are removed by
`spec prune` once resolved. Ticket branches are kept as history.

## Structured lines (the only thing the runner parses)

Near the top (first 30 lines) of each ticket file:

```
**Status:** ready-for-agent
**Blocked by:** 01, 03        (or "None (can start immediately)")
```

- `Status:` — one of the triage vocabulary (`ready-for-agent`,
  `needs-triage`, `needs-info`, `ready-for-human`, `wontfix`) plus the run
  states `claimed` and `resolved`. Anything that is not `ready-for-agent`
  is not claimable; anything that is not `resolved` is not done.
- `Blocked by:` — ticket **numbers**, comma-separated. Titles are not edge
  identifiers; a ticket whose blockers are all `resolved` is on the
  frontier.

## Status transitions (runner-owned)

| Transition            | Command                          |
|-----------------------|----------------------------------|
| → `claimed`           | `spec claim <slug> <NN>`         |
| → `resolved`          | `spec integrate <slug> <NN>` (after a validated report and successful merge) |

## Budgets (runner-enforced)

| Config key              | Default | Meaning                                              |
|-------------------------|---------|------------------------------------------------------|
| `max_turns_per_ticket`  | 50      | `Turns:` in the report must be ≤ this                |
| `max_report_lines`      | 30      | report file must be ≤ this many lines                |
| `max_wall_seconds`      | 3600    | hard cap when spawning via `spec spawn`              |

A report that violates a budget is rejected (exit 3). The remedy is always
the same: split the ticket per `/to-tickets` sizing rules and respawn.
Prose cannot enforce a budget; the runner can.

## Report format (implementer writes, runner validates)

`<NN>-<slug>-report.md`, at most `max_report_lines` lines, all five fields
required:

```
Ticket: 07-runner-designs-artifacts
Files: seqpatchcore/runner.py, seqpatchcore/designs.py, tests/test_runner.py
Tests: 14 passed (pytest -x --tb=short)
Turns: 41
Deviations: designs config schema differs from ticket — see designs.md ADR
```

`Deviations:` is `None` when the ticket landed as written. Full diffs stay
in git; nobody pastes diffs into conversations.

## Commands

All commands run inside the target repo. The runner touches only refs,
worktrees, and `.scratch/` — never the user's current checkout.

| Command                        | Effect                                                                 |
|--------------------------------|------------------------------------------------------------------------|
| `spec init <slug>`             | create `integration/<slug>` from `main_branch` if missing             |
| `spec frontier <slug>`         | list tickets that are `ready-for-agent` with all blockers `resolved`  |
| `spec claim <slug> <NN>`       | set `claimed`, create branch + worktree off the integration tip       |
| `spec integrate <slug> <NN>`   | validate report, merge into integration (no-ff), set `resolved`. Exit 2 = conflict: resolve in the integration worktree, commit, rerun. Exit 3 = report rejected |
| `spec accept <slug> <NN> [r]`  | validate a report only (no merge, no status change)                   |
| `spec status <slug>`           | ticket table from disk — the recovery point after any crash or compaction |
| `spec prune <slug>`            | remove worktrees of resolved tickets                                   |
| `spec spawn <slug> <NN>`       | run `spawn_command` (if configured) with a wall-clock cap              |

## Config (`.scratch/spec-runner.jsonc`, all keys optional)

```jsonc
{
  "main_branch": "main",
  "branch_prefix": "ticket/",
  "integration_prefix": "integration/",
  "worktree_dir": ".spec-worktrees",
  "max_turns_per_ticket": 50,
  "max_report_lines": 30,
  "max_wall_seconds": 3600,
  "spawn_command": ""
}
```

`spawn_command` is a shell template with placeholders `{ticket}` (abs path
to the ticket file), `{worktree}`, `{report}`, `{branch}`, `{turns}`
(budget), `{wall}` (time cap). Leave empty to spawn subagents manually via
the agent tooling. No `//` inside values (comment stripping is naive).

## Non-goals

- The runner does not choose what to implement, how to test, or whether a
  spec is well-sized. Agents and `/to-tickets` own that.
- The runner does not target remote trackers (GitHub/GitLab). A tracker
  adapter can implement the same structured-line contract later; the
  command surface stays identical.
