# Spec runner contract

contract-version: 2

This contract defines the interface between three parties:

1. **Ticket authors** (`/to-tickets`, `/wayfinder`, humans) write tickets
   carrying a few structured lines or labels.
2. **The runner** (`scripts/spec`) is a state machine that reads only those
   lines and labels, and owns branches, worktrees, merges, budgets, and status
   transitions.
3. **Agents** (implementers, mergers, reviewers, the orchestrator) do the
   judgment work the runner cannot.

The runner never interprets ticket bodies beyond the lines below. All
semantics live in the tickets; all state transitions live in the runner. That
separation is what keeps both general.

## Trackers

| Tracker  | Tickets are                                                        | Status lives in    |
|----------|--------------------------------------------------------------------|--------------------|
| `local`  | files `.scratch/<slug>/issues/<NN>-<name>.md`                      | the `Status:` line |
| `github` | sub-issues of the spec issue, or issues with a `Part of #<spec>` line in their first 30 lines | labels and open/closed state |

The tracker is the `tracker` config key. Without it the runner picks `local`
when `.scratch/<slug>/issues/` exists, and `github` when the feature config
names a `github_parent` (written by `spec init <slug> --github-parent <N>`).
The GitHub tracker needs the `gh` CLI, installed and authenticated.

## Layout

```
.scratch/
  spec-runner.jsonc            optional repo config (see Config)
  <slug>/
    spec.md                    local tracker: the spec (prose, never parsed)
    issues/<NN>-<name>.md      local tracker: one ticket per file, from 01
    reports/<key>-report.md    implementer reports, both trackers
    runs/<time>-<pid>/         `spec run`: summary.md (the run's result), events.log,
                               usage.tsv (token usage), review.md, review.json and
                               review.log, one log per implementer, integrate and
                               merge logs
    runs/<time>-<pid>-review/  `spec review`: review.md and review.log
    spec-runner.jsonc          optional feature config, overrides the repo's
```

`<key>` is the ticket file name without `.md` (local) or the issue number
(GitHub). A report written next to its ticket, as contract version 1 placed
it, is still accepted.

Worktrees live under `worktree_dir` (default
`.spec-worktrees/<slug>/<key>`), which the runner adds to `.git/info/exclude`.
The integration worktree (`<slug>/_integration`) is created on demand by
`integrate` and removed by `prune` once no ticket is claimed. Ticket worktrees
are removed by `prune` once resolved; ticket branches are kept as history.

The runner always works from the main checkout's root, so every command also
works from inside a ticket worktree.

## Structured lines (the only thing the runner parses)

In the first 30 lines of a ticket (the file, or the GitHub issue body), in any
markdown bold variant (`Name: v`, `**Name:** v`, `**Name**: v`):

```
**Status:** ready-for-agent                     (local tracker only)
**Blocked by:** 01, 03                           local: ticket numbers
**Blocked by:** #41, #42                         GitHub: issue numbers
**Blocked by:** None (can start immediately)
```

- `Blocked by:` holds **numbers only**, or a value starting with `None`.
  Titles or prose there are a contract violation: the runner warns, shows the
  edge as `INVALID` in `status`, and keeps the ticket off the frontier rather
  than guess. A local ticket without a `Blocked by:` line is treated the same.
- On GitHub, native issue dependencies ("blocked by") count as edges too,
  merged with the body line. Either is enough.

## Statuses

The triage vocabulary (`ready-for-agent`, `needs-triage`, `needs-info`,
`ready-for-human`, `wontfix`) plus the run states `claimed` and `resolved`.
Only `ready-for-agent` is claimable; only `resolved` satisfies a blocker.

On GitHub, statuses are labels, read in this order:

| Issue                              | Status                |
|------------------------------------|-----------------------|
| closed as completed                | `resolved`            |
| closed as not planned              | `wontfix`             |
| open, label `resolved`             | `resolved`            |
| open, label `claimed`              | `claimed`             |
| open, label `ready-for-agent`      | `ready-for-agent`     |
| open, another triage label or none | that label, or `needs-triage` |

A ticket is `resolved` as soon as it merges into the integration branch,
while its issue stays open. That is what lets blocked tickets start mid-run;
the issues close when the integration PR merges (`spec pr-body` writes the
`Closes #N` lines).

## Status transitions (runner-owned)

| Transition    | Command                                                         |
|---------------|-----------------------------------------------------------------|
| → `claimed`   | `spec claim <slug> <id>` (only from `ready-for-agent`, only on the frontier) |
| → `resolved`  | `spec integrate <slug> <id>` (after a validated report and a clean merge) |

## Budgets (runner-enforced)

| Config key             | Default | Meaning                                         |
|------------------------|---------|-------------------------------------------------|
| `max_turns_per_ticket` | 40      | turns an implementer may take (see below)       |
| `max_report_lines`     | 30      | the report file must be at most this many lines |
| `max_wall_seconds`     | 3600    | hard cap on `spec spawn`; exit 124 when hit     |

A report that breaks a budget is rejected (exit 3). The remedy is always the
same: split the ticket per `/to-tickets` sizing rules and respawn. Prose
cannot enforce a budget; the runner can.

Which turn count is checked depends on what the runner can measure. Under
`spec run`, when the implementer ends with the JSON result line of
`claude -p ... --output-format json`, its real `num_turns` is the count: over
`max_turns_per_ticket` parks the ticket, whatever the report says, and the
report's `Turns:` becomes optional and only informational. Otherwise (no
JSON line, a `num_turns` of 0, or `spec integrate` run by hand) the report's
self-reported `Turns:` must be 1 to `max_turns_per_ticket`.

Checking after the fact only refuses the work: the tokens are already spent,
and each turn costs more than the last because it rereads the whole context
so far. To stop an implementer at the budget instead, pass
`--max-turns {turns}` to `claude -p` in `spawn_command` (and in
`merge_command`). When `claude -p` stops at that cap it exits 1 with
`"subtype":"error_max_turns"`; `spec run` parks the ticket as "hit the turn
cap" and still records its usage. A `--max-budget-usd` stop is named the
same way.

A turn is one model call, and every tool call costs one, so the budget is on
the scale of `num_turns`, not of a human's sense of "steps". The default of
40 comes from a real run of six tickets sized by `/to-tickets` (a one-function
helper up to a CLI subcommand with a refactor): implementers took 6 to 26
turns, mergers 4 to 15, and 40 is the largest times 1.5. Calibrate your own
from the `turns` column of `runs/*/usage.tsv`: the largest ticket that should
land, times about 1.5. A cap far above that only lets a stuck agent spend
more before it stops.

## Report format (the implementer writes, the runner validates)

`.scratch/<slug>/reports/<key>-report.md` (the absolute path is in
`spec brief`), at most `max_report_lines` lines. The first five fields are
required and non-empty (`Turns:` only while the runner has no measured
count, see "Budgets"); `Notes:` is optional:

```
Ticket: 07-runner-designs-artifacts
Files: seqpatchcore/runner.py, seqpatchcore/designs.py, tests/test_runner.py
Tests: 14 passed (pytest -x --tb=short)
Turns: 41
Deviations: designs config schema differs from ticket, see designs.md ADR
Notes: the ticket's retry example contradicts the spec's timeout section
```

`Turns:` is read as its first number. `Deviations:` is `None` when the ticket
landed as written. `Notes:` is for anything a reviewer should know that is
not a departure from the ticket: a doubt about the ticket or the spec, a
surprising result, a follow-up. Leave it out or write `None` when there is
nothing.

Every `Deviations:` and `Notes:` that is not `None` is surfaced where a human
will see it, so a concern raised in an unattended run is not lost in a log:
`spec notes` lists them, `spec run` prints them for the tickets it touched
(on exit 0 too), `spec pr-body` adds a "Notes from implementers" section, and
on GitHub they are part of the report comment. Full diffs stay in git; nobody pastes diffs into
conversations.

## Commands

Ticket ids: `NN`, an unpadded number, or the file name `NN-name` (local); the
issue number, with or without `#` (GitHub).

| Command                         | Effect                                                                 |
|---------------------------------|------------------------------------------------------------------------|
| `spec init <slug> [--github-parent N]` | create `integration/<slug>` from `main_branch`; GitHub: record the spec issue, create the `claimed` and `resolved` labels |
| `spec frontier <slug>`          | ids of tickets that are `ready-for-agent` with every blocker `resolved` |
| `spec claim <slug> <id>`        | set `claimed`, create branch `<branch_prefix><slug>/<NN>` and its worktree off the integration tip |
| `spec brief <slug> <id>`        | print the implementer's context pointers, budgets, and report format    |
| `spec integrate <slug> <id>`    | validate the report, merge into integration (no-ff), set `resolved`; GitHub: post the report as a comment. Exit 2 = conflict: resolve in the integration worktree, commit, rerun. Exit 3 = report rejected |
| `spec accept <slug> <id> [r]`   | validate a report only (no merge, no status change)                     |
| `spec status <slug>`            | ticket table from the tracker: the recovery point after any crash or compaction |
| `spec pr-body <slug>`           | markdown PR body: landed and not-landed tickets, implementers' notes; GitHub: `Closes #N` per resolved ticket |
| `spec notes <slug>`             | every non-`None` `Deviations:` and `Notes:` line, per ticket            |
| `spec prune <slug>`             | remove worktrees of resolved tickets, and the integration worktree when nothing is claimed |
| `spec spawn <slug> <id>`        | run `spawn_command` for a claimed ticket under `max_wall_seconds`       |
| `spec run <slug> [--parallel N] [--no-review]` | drive the whole graph with no orchestrator (see below) |
| `spec review <slug>`            | run `review_command` once on the integration branch tip, now           |
| `spec reset <slug> <id>`        | put a claimed ticket back to `ready-for-agent`; deletes its branch, worktree, and report |

Exit codes: 0 ok, 1 usage or state error, 2 merge conflict, 3 report
rejected, 4 `run` finished with tickets that need a human, 124 `spawn` hit
its wall-clock cap, 130 `run` was interrupted.

## `spec run`: the orchestrator-free loop

`spec run` is the deterministic driver: no agent decides what happens next.
It needs `spawn_command`, and calls an agent only at the leaves.

1. **Resume.** A ticket already `claimed` when the run starts has no
   implementer. With a report it is integrated; without one it is parked.
2. **Fill.** While fewer than `max_parallel` implementers run, claim the next
   frontier ticket and start `spec spawn` for it in the background.
3. **Land.** When an implementer exits 0, `integrate` it. A conflict runs
   `merge_command` in the integration worktree (if set), then integrates
   again. The frontier is recomputed after every landing, so a ticket starts
   the moment its last blocker lands.
4. **Park** whatever needs judgment, and keep going with the rest of the
   graph: a rejected or missing report, an implementer that failed, hit
   `max_wall_seconds`, hit its `--max-turns` cap, or took more measured turns
   than `max_turns_per_ticket`, a conflict with no (or a failing) `merge_command`, a
   failed claim. A parked ticket stays `claimed` and unmerged, and the
   integration worktree is left clean (any half-done merge is aborted), so
   nothing parked blocks unrelated tickets.
5. **Stop** when nothing runs and nothing more can start. Print the
   implementers' notes and deviations for every ticket landed or parked in
   this run. Exit 0 when every ticket is `resolved`; otherwise exit 4 with
   one line per unresolved ticket and why: parked (with the reason), never
   reached (a blocker did not land), an invalid edge, or a triage status only
   a human can change.
6. **Review**, once, only when every ticket is `resolved` (a half-built spec
   reads every missing ticket as a defect), unless `--no-review` is given or
   no `review_command` is set. The review runs in a throwaway detached
   worktree at the integration tip, so it can never move the branch: any
   commit it makes is discarded and reported. Its stdout becomes
   `review.md`, its stderr `review.log`. A failed or timed-out review is
   reported but does not change the exit code: the work did land. With
   `review_models` naming several models, one review runs per model, one
   after another, into `review-1.md`, `review-2.md`, ... Different models
   miss different things; a finding they share is the most likely to be real.
   When `fix_command` is set, a single review goes to `review-1.md` too,
   because `review.md` is then the fixer's output. Then, if `fix_command` is
   set and at least one review succeeded, **one fix round** runs (see "Fix
   round"), unless every successful review says only `None` (nothing to
   fix). It never repeats, so there is no review/fix loop.
7. **Summarize** into `runs/<run>/summary.md`: result and exit code, tickets
   landed in this run, what needs a human and why, implementers' notes, the
   review's status and path, token usage, quota used (with `quota_command`),
   and the next step. Its path is the
   last line printed, so an unattended run loses nothing when its terminal is
   gone.

### Token usage

When an agent command ends with the JSON result line that
`claude -p ... --output-format json` prints, the runner records that agent's
real usage: turns, fresh input, cache writes, cache reads, output tokens,
cost in USD, time, and model. Implementers, the merger, and the reviewer
each get a row in `runs/<run>/usage.tsv` (tab-separated, header
`role ticket turns input cache_write cache_read output cost_usd seconds model`,
so runs can be compared). The model is the one configured for that role (see
`{model}`), or else the model names `claude -p` reports, or `-`. `summary.md` shows them as a table with a total row,
the terminal prints the total, and `events.log` shows cost and turns as each
implementer finishes. `spec review` writes its own `usage.tsv`.

The runner reads `opencode run --format json` output the same way. opencode
prints one event per line and no result line, so the runner sums its
`step_finish` events: one per model call (a turn), with input, output plus
reasoning, cache reads and writes, and cost. opencode reports a cost of 0 for
a model it has no price for; give the model a `cost` in the opencode config to
get one. See "Agents other than `claude -p`".

With JSON output the review's stdout is JSON: the runner keeps it as
`review.json` and writes the result text (with opencode, the text of the
last step) to `review.md` (this needs
`python3` or `jq`; without either, `review.md` keeps the raw JSON). Agents
that print no such line simply have no row; nothing else changes. Numbers
are read without a JSON tool and summed in the C locale.

After exit 4: fix the cause, `spec reset` each parked ticket you want retried
(or write its report by hand to keep its work), and rerun `spec run`. One run
per feature at a time (a lock in `runs/.lock`; a lock left by a dead process
is taken over). `TERM` or `INT` stops the implementers and exits 130; their
tickets stay `claimed` for the next run to resume or park.

`spec run` does not fix review findings or open the PR. Those stay with you
(or the orchestrator): act on the review, then `spec pr-body`.

The runner touches git refs, its worktrees, `.scratch/<slug>/`, and on
GitHub the run's labels and comments. It never touches the user's current
checkout and never closes an issue.

## Config (all keys optional)

Read from `.scratch/<slug>/spec-runner.jsonc` first, then
`.scratch/spec-runner.jsonc`, then the user config, then the defaults. The
user config holds what every repo shares, such as the agent commands and
models: `~/.config/spec-runner/spec-runner.jsonc` (`$XDG_CONFIG_HOME` is
honoured), or the file `SPEC_RUNNER_USER_CONFIG` names. Each key is looked up
on its own, so a repo overrides one key and inherits the rest.

`"preset"`, set in any of those files, names a config shipped with this skill
in `presets/` (`"preset": "opencode"` loads `presets/opencode.jsonc`). It is
read after every config file and before the defaults, so the preset supplies
the agent commands and your files supply the models and anything else you
change. An unknown preset stops the runner and lists the shipped ones.

```jsonc
{
  "tracker": "",                 // "local" or "github"; empty: detect
  "github_parent": "",           // spec issue number (feature config)
  "main_branch": "main",
  "branch_prefix": "ticket/",
  "integration_prefix": "integration/",
  "worktree_dir": ".spec-worktrees",
  "notes_dir": "",               // empty: $TMPDIR/spec-notes/<repo>-<slug>
  "max_turns_per_ticket": 40,
  "max_report_lines": 30,
  "max_wall_seconds": 3600,
  "model": "",                   // {model} in every agent command
  "merge_model": "",             // {model} in merge_command; empty: model
  "review_model": "",            // {model} in review_command; empty: model
  "spawn_command": "",
  "max_parallel": 2,             // spec run: implementers at once
  "merge_command": "",           // spec run: conflict resolver, in the integration worktree
  "review_command": "",          // spec run / spec review: one review, stdout = review.md
  "quota_command": "",           // spec run: prints "label: number" lines, before and after
  "review_models": "",           // several reviews, one per model ("a, b"); empty: one, review_model
  "fix_command": "",             // spec run: one fix round after the review(s)
  "fix_model": "",               // {model} in fix_command; empty: model
  "test_command": "",            // spec run: checks the fix; a failure rolls it back
  "poll_seconds": 2              // spec run: how often it checks on implementers
}
```

One key per line. Comments start with `//` outside a string; a `//` inside a
string value (a URL) is kept.

Add `--output-format json` to every `claude -p` in these commands to measure
token usage (see "Token usage"), and `--max-turns {turns}` to the implementer
and merger to stop them at the turn budget (see "Budgets"). For example:

```jsonc
"spawn_command": "claude -p --output-format json --max-turns {turns} \"Implement {ticket} in {worktree}; write the report to {report}\"",
```

`spawn_command` and `merge_command` are shell templates with placeholders
`{ticket}` (absolute path of the ticket file, or `#N` on GitHub), `{id}`,
`{worktree}` (the ticket's), `{integration}` (the integration worktree),
`{report}`, `{branch}`, `{slug}`, `{runner}` (absolute path of this `spec`
script), `{turns}` (budget), `{wall}` (time cap), and
`{model}` (`model` in `spawn_command`, `merge_model` in `merge_command`, each
falling back to `model`). Values
are substituted as they are, unquoted. Both run under `max_wall_seconds`.
`spawn_command` must exit 0 only when the implementer finished;
`merge_command` runs inside the integration worktree with a merge in
conflict, and must commit the resolution and exit 0.

### Fix round

`fix_command` runs once, after the review(s), in the integration worktree,
with placeholders `{reviews}` (the successful reviews' absolute paths,
space-separated), `{review}` (where it writes the consolidated
`review.md`), `{model}` (`fix_model`, else `model`), `{spec}`, `{base}`,
`{integration_branch}`, `{integration}`, `{turns}`, and `{wall}`. Which
findings it applies is up to its prompt; with two reviews the natural rule is
"only what both reviews report", leaving the rest in `review.md` for a human.
Also limit it to bugs and missing tests: a review that notes a missing
feature (a spec gap) is still "agreed", and an unrestricted fixer will
design and build that feature in the fix round, unreviewed. Tell it not to
run a review of its own as well: a fixer that loads a review skill starts
review subagents, costs several times the reviews, and those subagents'
tokens are not in `usage.tsv`. It must commit what it fixes.

The runner keeps the fix only when it is safe: anything left uncommitted is
removed, and the integration branch goes back to where it was when the fixer
fails, stops at its turn cap or `max_wall_seconds`, or when `test_command`
(run afterwards in the integration worktree) fails. Without `test_command`
the commits stay unchecked. The summary says which happened; a discarded fix
does not change the exit code. Example (opencode, wrapped here):

```jsonc
"fix_command": "OPENCODE_CONFIG_CONTENT='...\"steps\":{turns}...' opencode run --standalone --format json --auto --agent spec-fixer -m {model} \"Code reviews of this branch: {reviews}. Write {review}: one list of findings, grouped as found by every review, and found by only one (say which). Then fix only the findings every review reports that are bugs or missing tests: never add a feature or change behaviour the spec leaves open, list those for a human instead. Do not run a review of your own: no review skills, no subagents. Run the tests and commit. Change nothing else.\"",
"test_command": "python3 -m unittest",
```

### Quota

`quota_command` reports how much of an allowance a run used, for a model
gateway or provider that exposes one. It is any shell command that prints
`label: number` lines, the number optionally followed by a unit (`daily:
0.47%`); other lines are ignored. `spec run` runs it at its start and at its
end (60 seconds each, no stdin), and `summary.md` gets a "Quota" table with
before, after, and the difference; the terminal prints the same on one line.
The difference includes anything else that used the same allowance during the
run. A failing command never fails the run: the summary says "not measured"
and its stderr is in `runs/<run>/quota.log`. Read secrets from the
environment, not the config file:

```jsonc
"quota_command": "curl -sS -m 20 -H \"Authorization: Bearer $GATEWAY_API_KEY\" https://gateway.example/v1/usage | jq -r '\"daily: \\(.daily_usage_ratio * 100)%\", \"monthly: \\(.monthly_usage_ratio * 100)%\"'",
```

### Agents other than `claude -p`

Any command works, since the templates are plain shell. With
[opencode](https://opencode.ai) and `--format json`, `spec run` also gets
usage, measured turns, and the turn cap, as with Claude. The `opencode`
preset holds all four commands (implementer, merger, reviewer, fixer), so a
user config can be just the models:

```jsonc
{
  "preset": "opencode",
  "model": "provider/implementer-model",
  "merge_model": "provider/merger-model",
  "review_models": "provider/reviewer-a, provider/reviewer-b",
  "fix_model": "provider/fixer-model"
}
```

Its implementer command, for reference:

```jsonc
"spawn_command": "b=\"$(bash {runner} brief {slug} {id})\" && cd {worktree} && OPENCODE_CONFIG_CONTENT='{\"agents\":{\"spec-implementer\":{\"description\":\"spec runner implementer\",\"mode\":\"primary\",\"steps\":{turns}}}}' opencode run --standalone --format json --auto --agent spec-implementer -m {model} \"You are an implementer subagent for one ticket. Your whole brief follows. $b\"",
```

- `"steps": {turns}` is the turn cap. opencode has no flag for it, so the
  command defines an agent inline through `OPENCODE_CONFIG_CONTENT`. At its
  cap opencode makes a last call without tools and exits 0, so the runner
  treats a run that used all `max_turns_per_ticket` steps as "hit the turn
  cap". The agent's `steps` must therefore be `{turns}`: a run that finishes
  on exactly its last allowed step is parked too.
- `--auto` approves every permission not explicitly denied, so an unattended
  agent never waits for an answer. `--standalone` gives each agent its own
  server.
- The brief tells the implementer to use the `tdd` skill: list this skill
  pack's `skills/engineering` directory under `skills` in the opencode config,
  or opencode will not find it.
- Do the same for `merge_command` and `review_command` (a review needs no
  `steps`).

`review_command` runs in a detached worktree at the integration tip, with
its own placeholders: `{spec}` (`#N` on GitHub, the absolute path of
`spec.md` locally), `{base}` (`main_branch`), `{integration_branch}`,
`{integration}` (the review worktree), `{review}` (where its stdout is
saved), `{wall}`, and `{model}` (`review_model`, else `model`). It should
print its findings on stdout and exit 0.

Put the model in the commands as `{model}` (`-m {model}` for opencode,
`--model {model}` for `claude -p`), so changing it is one config line and
`usage.tsv` records it. A command that uses `{model}` with no model set stops
`spec run` before any agent starts.

Quote every placeholder in a template (`\"{spec}\"` inside the JSON
string): GitHub values start with `#`, which begins a shell comment when
unquoted and silently drops the rest of the command. Leave `spawn_command`
empty to spawn subagents with the agent tooling instead (then `spec run` is
unavailable).

## Non-goals

- The runner does not choose what to implement, how to test, or whether a
  spec is well sized. Agents and `/to-tickets` own that.
- Trackers other than local markdown and GitHub. Another tracker can join
  behind the same command surface by mapping its own statuses and edges onto
  this contract.
