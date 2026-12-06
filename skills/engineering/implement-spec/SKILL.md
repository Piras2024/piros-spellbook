---
name: implement-spec
description: "Implement the result of /to-spec and /to-tickets in code."
disable-model-invocation: true
---

You have been provided a spec with tickets in the issue tracker. This skill's
runner (`scripts/spec` next to this file, called `spec` below) owns all
scheduling and state; you own judgment at the leaves. Read
[CONTRACT.md](./CONTRACT.md) first: it defines the ticket lines the runner
reads, the statuses, the budgets, the report format, and every command used
below.

The runner drives two trackers with the same commands:

- **Local markdown**: tickets are `.scratch/<slug>/issues/<NN>-<name>.md`.
- **GitHub**: tickets are sub-issues of the spec issue (or carry a
  `Part of #<spec>` line), and the runner talks to GitHub through `gh`, which
  must be installed and authenticated.

On any other tracker (GitLab, Linear, …) the runner does not apply: work the
same steps by hand through the tracker doc, keeping the contract's statuses.

## Unattended runs: `spec run`

When `spawn_command` is configured and the user wants the run to go on
without an orchestrating agent (overnight, AFK, or simply cheaper),
`spec run <slug> [--parallel N]` does all of step 3 deterministically: it
claims, spawns, integrates, recomputes the frontier, and parks anything that
needs judgment instead of deciding it. It ends by printing the implementers'
notes, runs `review_command` if every ticket landed (once, or once per
model in `review_models`), then an optional single fix round (`fix_command`,
rolled back if `test_command` fails), and writes
everything to `runs/<run>/summary.md` (its path is the last line printed),
including each agent's token usage and cost when the agent commands use
`claude -p ... --output-format json` (or `opencode run --format json`, see
CONTRACT.md, "Agents other than `claude -p`"). Add `--max-turns {turns}` to those
commands so an agent stops at the turn budget instead of spending past it.
Exit 0 means every ticket landed: go to step 4, starting from the summary's
notes and `review.md` instead of running a second review (when a fix round
ran, the summary says what it applied; the rest of `review.md` is yours). Exit 4 means some
tickets need a human: show the user the summary, and after the fixes,
`spec reset` the parked tickets and rerun. See CONTRACT.md, "`spec run`".

## Ground rules

- Never track run state in the conversation. The tracker, the worktrees, and
  the integration branch are the only state, and `spec status <slug>` reads
  the full picture back, including in a fresh session after a crash or
  compaction.
- Talk to subagents through **context pointers**, never pasted content.
  `spec brief <slug> <id>` prints exactly the pointers an implementer needs
  (ticket, spec, worktree, branch, absolute report path, notes directory,
  budgets) and the report format, so an implementer never reads CONTRACT.md:
  everything an agent reads stays in its context and is paid again at every
  later turn. Never paste file contents, diffs, or test output into prompts or
  into the orchestrator context.
- Start every subagent with a fresh context window, not a fork of this one.
- The runner enforces the budgets (report size, turns per ticket; under
  `spec run` with JSON output the turns are the agent's measured `num_turns`,
  not its own count). A rejected report or a blown budget is not an argument:
  it is the signal to split the ticket and respawn.

## Steps

1. Start the run:
   - Local: `bash <skill-dir>/scripts/spec init <slug>`.
   - GitHub: `bash <skill-dir>/scripts/spec init <slug> --github-parent <spec-issue>`,
     where `<slug>` is a short name you pick for the run. It records the spec
     issue and creates the `claimed` and `resolved` labels.

   Either way it creates `integration/<slug>` from the main branch. Check the
   ticket count it prints against the tracker before going on.

2. Optional: one exploration subagent collects whatever the tickets need
   (relevant files, external docs) and saves markdown notes in the notes
   directory `spec brief` prints, which is outside the repo. Implementers then
   spend their turns on implementation.

3. Loop until the frontier is empty:
   - `spec frontier <slug>` lists the claimable tickets. For each:
     `spec claim <slug> <id>` (branch and worktree off the integration tip).
   - Spawn one implementer subagent per claimed ticket, in the background so
     they run concurrently: `spec spawn <slug> <id>` when `spawn_command` is
     configured, otherwise your agent tooling. Its whole brief is the output
     of `spec brief <slug> <id>`. It builds the ticket with the `tdd` skill,
     running the project's tests fail-fast, commits in its worktree, and
     writes its report at the absolute path from the brief, putting anything
     a reviewer should know (a doubt about the ticket, a surprising result)
     on the report's `Notes:` line.
   - When an implementer finishes: `spec integrate <slug> <id>`. It validates
     the report, merges the ticket branch into the integration branch, and
     marks the ticket resolved (on GitHub it also posts the report as a
     comment on the issue).
     - Exit 2 (merge conflict): spawn a merger subagent to resolve it in the
       integration worktree the message names, commit, then rerun the same
       `integrate`.
     - Exit 3 (report rejected): the ticket is too big. Split it per
       `/to-tickets` sizing rules and respawn.
   - Rerun `spec frontier` after every integrate: a ticket starts as soon as
     its last blocker is resolved.

4. Frontier empty: read `spec notes <slug>` and act on anything that
   changes the plan (a flawed ticket, a follow-up); the rest goes to the user
   with the final report. Check `spec status <slug>`. Tickets left in `needs-*`,
   `ready-for-human`, or with an `INVALID` edge need the user, so list them
   for the user instead of guessing. Then run the `code-review` skill once on
   the integration branch and send every finding to one fresh fix
   subagent. It works in a worktree off the integration tip and lands with a
   plain merge; it does not open a second review round.

5. Close out:
   - GitHub, or any tracker that closes work through PRs: push the
     integration branch and open a PR with `spec pr-body <slug>` as its body.
     The `Closes #N` lines close exactly the resolved tickets when the PR
     merges. If a draft PR already exists, update its body and mark it ready.
   - Local markdown: the run ends on the integration branch. Report the branch
     and the `spec pr-body` summary to the user.

6. `spec prune <slug>` removes the ticket worktrees (branches are kept as
   history).
