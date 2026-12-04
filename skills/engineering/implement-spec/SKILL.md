---
name: implement-spec
description: "Implement the result of /to-spec and /to-tickets in code."
disable-model-invocation: true
---

You have been provided a spec with tickets in the issue tracker. This skill's
runner (`scripts/spec` next to this file) owns all scheduling and state; you
own judgment at the leaves. Read [CONTRACT.md](./CONTRACT.md) first — it
defines the file formats, statuses, budgets, and every command used below.

## Ground rules

- Never track run state in the conversation. Disk is the only state: the
  tracker files, the worktrees, the integration branch. Any session can
  recover the full picture with `spec status <slug>` — including a fresh
  session after a crash or compaction.
- Communicate with subagents through **context pointers** — ticket paths,
  the spec path, the exploration-notes directory, commit SHAs. Never paste
  file contents into prompts; never paste diffs or test output into the
  orchestrator context.
- The runner enforces the budgets (report size, turns per ticket). A
  rejected report or blown budget is not an argument — it is a signal to
  split the ticket and respawn.

## Steps

1. `bash <skill-dir>/scripts/spec init <slug>` — creates
   `integration/<slug>` from the main branch if missing.

2. Optional: one exploration subagent collects whatever the tickets need
   (relevant files, external docs) and saves markdown notes **outside the
   repo**, so implementers focus on implementation. Give every implementer
   the notes directory.

3. Loop until the frontier is empty:
   - `spec frontier <slug>` → `spec claim <slug> <NN>` (branch + worktree,
     based on the integration tip).
   - Spawn an implementer subagent per claimed ticket — `spec spawn` when
     `spawn_command` is configured, otherwise your agent tooling; background
     for concurrency. Its brief is pointers only. It builds the ticket with
     the `tdd` skill (run tests with `-x --tb=short`) and writes the report
     per the contract.
   - When an implementer finishes: `spec integrate <slug> <NN>` — validates
     the report, merges into the integration branch, marks the ticket
     resolved. Exit 2 (conflict) → spawn a merger subagent to resolve in the
     integration worktree, commit, rerun. Exit 3 (report rejected) → the
     ticket is too big: split it per `/to-tickets` sizing rules and respawn.
   - Kick off newly unblocked tickets as the frontier moves.

4. Frontier empty → run the `code-review` skill on the integration branch.
   Fix all findings in one fresh implementer subagent (same claim → report
   → integrate loop, its own ticket and report).

5. If a draft PR exists, mark it ready; otherwise resolve the tickets the
   way the issue tracker closes work and report the integration branch.

6. `spec prune <slug>` removes merged worktrees (branches are kept).
