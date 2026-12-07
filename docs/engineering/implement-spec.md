## What it does

`implement-spec` takes a [spec](https://www.aihero.dev/ai-coding-dictionary/spec) and its [tickets](https://www.aihero.dev/ai-coding-dictionary/ticket) and lands the whole thing in one run. The orchestrating [agent](https://www.aihero.dev/ai-coding-dictionary/agent) hands each ticket to an implementer [subagent](https://www.aihero.dev/ai-coding-dictionary/subagent) working in its own git worktree, merges each finished branch into a single **integration branch**, runs [code-review](https://aihero.dev/skills-code-review) over the result, and resolves the tickets.

It reads the tickets as a **task graph**, not a list. Blocking edges decide what can start, so at any moment there is a **frontier** of tickets whose blockers have all landed, and every ticket on the frontier runs at once. That is the difference from working the tickets one by one. The graph's shape sets the pace, not the tickets' order on the tracker.

The bookkeeping is not left to the agent. A small **runner** script that ships with the skill owns every state change: it computes the frontier, claims tickets, creates the branches and worktrees, validates each implementer's report, merges, and marks tickets resolved. The agent only makes the judgment calls (what to build, how to resolve a conflict, when a ticket is too big), so a run survives a crash or a compaction: `spec status` reads the whole picture back from the tracker.

## When to reach for it

You invoke this by typing `/implement-spec`, and the agent won't reach for it on its own.

| Your situation | Reach for |
| --- | --- |
| A spec, split into tickets with blocking edges, that you want landed in one run | `/implement-spec` |
| One ticket at a time, in your own [context window](https://www.aihero.dev/ai-coding-dictionary/context-window), [clearing](https://www.aihero.dev/ai-coding-dictionary/clearing) between tickets | [implement](https://aihero.dev/skills-implement) |
| A spec that isn't split into tickets yet | [to-tickets](https://aihero.dev/skills-to-tickets) first |
| A small piece of work with no real graph to it | [implement](https://aihero.dev/skills-implement) directly |

## Prerequisites

- **An issue tracker.** The skill reads the tickets from, and resolves them on, the tracker [setup-matt-pocock-skills](https://aihero.dev/skills-setup-matt-pocock-skills) configured. The runner drives two of them: local markdown files, and GitHub issues (the tickets are sub-issues of the spec issue, through the [`gh` CLI](https://cli.github.com), installed and authenticated). On any other tracker the agent works the same steps by hand.
- **Tickets with blocking edges**, as [to-tickets](https://aihero.dev/skills-to-tickets) writes them: ticket numbers in a `Blocked by:` line, or native GitHub dependencies. Without edges the graph is flat and every ticket starts at once. An edge written as a title instead of a number keeps that ticket from starting, and `spec status` flags it, rather than letting the runner guess.
- **A [harness](https://www.aihero.dev/ai-coding-dictionary/harness) that runs subagents in the background and gives each one a git worktree.** The skill exists to run tickets at the same time, so on a harness that runs subagents one at a time, it is only a slower `implement`.

## The integration branch

Everything lands on one branch. For each ticket, the runner creates a worktree off the integration branch's tip. The implementer builds the ticket there with [tdd](https://aihero.dev/skills-tdd), red-green one slice at a time, and writes a five-line report (ticket, files, tests, turns, deviations). The runner then checks the report against the run's budgets and merges the ticket branch. A report that is too long, or a ticket that took too many turns, is rejected: the fix is to split the ticket, not to argue with the budget. Under `spec run` with `claude -p --output-format json`, the turns checked are the ones the agent really took, not the number it writes in its report. That check comes after the tokens are spent, and every turn rereads the whole context so far, so pass `--max-turns {turns}` in the agent command too: the agent then stops at the budget and the ticket is parked as "hit the turn cap". A merge conflict goes to a merger subagent, and the run carries on.

The tracker decides whether a pull request exists at all. On GitHub, the run ends with one PR from the integration branch whose body closes exactly the tickets that landed. On a local markdown tracker, the run stops on the integration branch with every ticket resolved, fully offline.

Implementers talk to the orchestrator through [context pointers](https://www.aihero.dev/ai-coding-dictionary/context-pointer) (the spec, the ticket, shared exploration notes, earlier commits) rather than pasted summaries. This keeps each subagent's prompt small and leaves room in the orchestrator's window for the graph.

## Common questions

**How is this different from running `/implement` on each ticket myself?**

This is the question the skill exists to answer. Before it shipped, people kept building their own versions, and one user described the need: they wanted "subagents implement the tickets" instead of having "to individually create new session and tell them to implement a ticket one by one, when a spec may contain over 5 tickets." With `implement` you are the dispatcher: one [session](https://www.aihero.dev/ai-coding-dictionary/session) per ticket, clearing in between, and keeping track yourself of which tickets are unblocked. `implement-spec` hands that job to one orchestrating session. The price is that you no longer read each ticket's work as it lands; you review the integration branch at the end. To start a run, clear the context and type `/implement-spec` with a pointer to the spec (an issue number or a file path). For a small change with no real graph, skip it and use `implement` directly.

**Does it need GitHub? I want it to stop at the branch.**

No, not any more. One user who liked the in-progress version had exactly this complaint: "it creates a PR at the end, which requires an online repository like GitHub. I wish it could do the same work offline and stop at the branch where all the work is merged." The run now ends on the integration branch. A PR opens only when the configured tracker closes work through PRs or you ask for one, so on a local markdown tracker the run ends with every ticket resolved and the work merged on the branch.

**Its review and fix loop ran for hours, or kept "fixing" tickets that hadn't been built yet.**

Both happen when `code-review` runs anywhere other than the one point the skill gives it. It compares the code against the whole spec, so it only makes sense once every ticket has landed. If it runs mid-run, every unbuilt ticket reads as a failure. The agent then builds that ticket, and that triggers another review. At the end, the skill runs `code-review` once and sends every finding to one fix subagent, but it doesn't yet say when to stop after that fix. One user reported a five-ticket feature where "the review and fix loop took roughly four hours". If you see a second broad review start, tell it to run focused checks for the fixed findings and stop. Expect that first review to find real problems. The run's output is a draft that the review completes, not something to ship on its own.

**Does it drive tdd like implement does?**

It does now, though it didn't at first. Users running the in-progress version noticed that "the implementer subagents don't inherit the /tdd directive", so red-green stopped as soon as they scaled up from one ticket to a whole spec. Each implementer now builds its ticket with `tdd`. There is still no step where you agree seams interactively, as there is in an `implement` session, so name the seams in the spec or the tickets if you want them pinned.

**Two implementers running in parallel collided on the same file, or picked different names for the same thing.**

Worktrees don't remove collisions; they postpone them to merge time. A blocking edge written from ticket text is a guess about which files each ticket will touch, and two tickets on "different parts of the codebase" still share a message catalogue, a config registry, or a type. Each implementer sees only its own ticket and the shared notes, never the other's work in progress, so one user's web and mobile tickets added the same string as `blockedSince` and `blockedOn`. When two frontier tickets touch one shared file, either add a blocking edge between them so they run one after the other, or have the exploration notes fix the exact names each ticket adds.

**Blocked tickets never start, even after their blocker has merged.**

This was a real problem on GitHub: the tracker's blocked-by count only drops when a blocker *closes*, and tickets close when the PR merges, at the end of the run. The runner no longer waits for that. A ticket counts as done the moment it merges into the integration branch (it gets a `resolved` label and stays open until the PR merges), so the tickets it blocks start straight away. If a ticket still won't start, `spec status` shows why: a blocker that hasn't landed, or an edge written as a title instead of a number.

**Does this replace Sandcastle or an AFK script?**

Partly. People ask because the skills now reach into implementation: "is Sandcastle still relevant? Your skills now seem to be able to handle implementation as well." By default `implement-spec` puts an agent in charge of orchestration inside one harness session, which needs no infrastructure and lets you watch and steer. For work that is truly [AFK](https://www.aihero.dev/ai-coding-dictionary/afk), a deterministic loop is faster, cheaper, and more reliable, because no agent makes the orchestration decisions. The runner ships one: with a `spawn_command` configured (a headless agent CLI), `spec run` claims, spawns, and integrates the whole graph on its own, up to N tickets at once. It calls an agent only at the leaves (implement a ticket, resolve a conflict) and **parks** anything that needs judgment, such as a rejected report or a failed implementer, while the rest of the graph keeps landing. When every ticket lands it can also run a code review (`review_command`) in a throwaway worktree, or one per model (`review_models`) so two different models check each other. An optional single fix round (`fix_command`) then applies the findings you choose, typically only those every review agrees on, and the runner rolls it back if your `test_command` fails. It is skipped when every review finds nothing. It never repeats, so there is no review/fix loop. You come back to an integration branch and a `summary.md` with what landed, what needs you, the implementers' notes, the review, and what every agent cost in tokens and dollars (when the agents run as `claude -p --output-format json`, or as `opencode run --format json` with any model opencode can reach). Sandcastle still earns its place when you want sandboxed infrastructure around those agents.

**Do I have to configure the runner again in every repo?**

No. Put what every repo shares, such as the agent commands and which model plays each role, in `~/.config/spec-runner/spec-runner.jsonc`. A repo's `.scratch/spec-runner.jsonc` and a spec's own `spec-runner.jsonc` still win, one key at a time, so a repo can change its test command and keep your models. With opencode, `"preset": "opencode"` supplies all four agent commands from the skill, so your file can hold just the models, and command fixes arrive with plugin updates.

**A ticket's key test was skipped inside its worktree, and it reported green.**

A worktree holds only what git tracks. Tests that read gitignored fixtures, local databases, or credentials can silently skip there. For a ticket whose verification depends on untracked material, tell the orchestrator to run it in the main checkout instead.

## It's working if

- Several implementers are running at once whenever the graph allows, not one after another.
- A ticket starts as soon as its last blocker lands on the integration branch, not when the whole run ends.
- Every ticket's trace shows `tdd` running, with a failing test before the code.
- Merges into the integration branch go through cleanly; a conflict is an exception that a merger subagent resolves, not the norm.
- `spec status` at any point matches what you see on the tracker.
- An unattended `spec run` ends either with exit 0, or with a short list where each unresolved ticket has a concrete reason next to it, and either way leaves a `summary.md` you can read after the terminal is gone.
- When an implementer doubts its ticket, you hear about it: the doubt is in the run's closing summary and in the PR body, not only in a log nobody opens.
- The run ends on one branch with every ticket resolved, and a PR only if your tracker wanted one.

## Where it fits

`implement-spec` is the build step of the main chain, as the parallel alternative to running [implement](https://aihero.dev/skills-implement) once per ticket:

```txt
grill-with-docs → to-spec → to-tickets → implement-spec → retro
```

Its neighbours are [to-tickets](https://aihero.dev/skills-to-tickets), which declares the blocking edges it reads as a task graph, and [code-review](https://aihero.dev/skills-code-review), which it runs over the integration branch before closing out. [ask-matt](https://aihero.dev/skills-ask-matt) is the router over the whole set when you are not sure which flow you are in.
