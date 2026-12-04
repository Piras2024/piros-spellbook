---
name: session-guard
description: "Install, configure, and operate session-guard: a resume-guard and idle-handoff daemon for Kilo sessions. Warns before reopening an expensive idle session (provider cache expired → full-price re-send) and auto-nudges forgotten hot sessions to write their handoff. Covers install, config knobs, the kilo.db SQL, and the measured cache-TTL table."
disable-model-invocation: true
---

# session-guard

Two guards over the live Kilo session database (`kilo.db`, opened read-only
via `file:...?mode=ro` — the tool never writes it):

- **`check`** — resume guard, wired into your `kilo` shell entrypoint.
  Before a TUI resume, it reads the session you are about to reopen and
  warns when the context is expensive and the cache is certainly gone.
- **`watch`** — cron daemon. Finds the hottest (largest-context) top-level
  session that went idle past the cache-TTL cliff and injects ONE turn via
  non-interactive `kilo run -s <id>` telling that agent to write its
  handoff now. One nudge per session (marker file), never a loop.

Runner-style script: `scripts/kilo-guard` next to this file. Same config
conventions as implement-spec's `scripts/spec` (flat JSONC keys, `//`
comments, `~` expanded).

## Install (agent-runnable)

When the user invokes this skill, perform the wiring by running:

```bash
bash <this-skill-dir>/scripts/kilo-guard install
```

That single idempotent command does everything:

1. Appends a `kilo()` wrapper to `~/.bashrc` (between
   `# >>> kilo-guard >>>` markers) that runs `kilo-guard check` before
   every TUI launch — `check` exits 3 on a warning and the wrapper
   continues regardless (soft block).
2. Adds TWO crontab lines (one pass per minute for the daemon, every
   5 min for alerts; empty passes log nothing):

   ```
   * * * * *  …/kilo-guard watch --once >> …/cron.log 2>&1
   */5 * * * * …/kilo-guard alert      >> …/cron.log 2>&1
   ```

   `alert` is the coverage for sessions used in the VS Code extension
   (the bashrc wrapper only guards terminal `kilo` launches): same
   candidate logic, but it sends a desktop notification instead of
   injecting, with a per-session cooldown (`alert_cooldown_seconds`,
   default 1800 — applies to failures too, so a machine without a
   notification daemon is not hammered). It never injects anything.

If `crontab` is missing, the command prints the line to add by hand.
Verify afterwards with `crontab -l | grep kilo-guard` and
`kilo-guard check -v`; `kilo-guard uninstall` removes both wirings. Cron
PATH lacks miniconda — the script resolves `sqlite3`/`python3`/`kilo`
from absolute locations internally, so no PATH setup is needed. Or run
the daemon as a plain loop in tmux: `kilo-guard watch`.

## The measured TTL table (Dec 2026, 20 controlled probes)

| idle gap        | prefix-cache state                                             |
|-----------------|----------------------------------------------------------------|
| ≤ 60 s          | fully reliable (151k-context probe fully warm at 60 s)         |
| ~2 – 10 min     | progressive chunk-wise expiry — coin-flip region               |
| > 10 min        | only the first **~19.3k tokens** survive; everything beyond re-sends at full price |

Measured anchors: 130k session + 5 min pause → 131k uncached re-send;
24k session + 10 min → 4.7k re-send. Consequence: any pause ≥ 2 min in a
>50k session → handoff + `/new` (~15-50k) instead of resuming 200-300k.

## Commands

```
kilo-guard check [-v] [session-id-prefix]  # default: latest top-level session in $PWD
kilo-guard watch [--once] [--dry-run] [--session <id-prefix>]
                                           # --session forces a target (testing/ops)
kilo-guard alert [session-id-prefix]       # desktop-notify instead of injecting
kilo-guard status                          # watch.log tail + armed markers
kilo-guard mark-clear <session-id-prefix>  # re-arm nudging for a session
```

`check` exit codes: `0` ok/quiet · `3` expensive-idle warning (stderr) ·
`4` unknown session prefix · `1` error. `-v` prints the one-line state even
when nothing is wrong. When triggered it prints: estimated full-price
re-send (`context − 19.3k`), session id/slug, idle age, and the newest
`/tmp/kilo/handoff-*.md` with its age.

## Config knobs

File `~/.config/kilo/session-guard.jsonc` (flat, single-line keys) or env
`KILO_GUARD_<UPPER_KEY>` (env wins). Defaults shown:

```jsonc
{
  "db_path": "~/.local/share/kilo/kilo.db",
  "sqlite_bin": "auto",            // PATH → ~/miniconda3/bin/sqlite3 → python3 shim
  "kilo_bin": "auto",              // PATH → newest ~/.vscode-server kilocode extension
  "idle_seconds": 120,             // the 2-min expiry-onset cliff
  "min_context": 50000,            // below this a resume is always cheap
  "surviving_prefix": 19300,       // tokens that survive full expiry
  "handoff_dir": "/tmp/kilo",      // where existing handoffs live (read; extend if writable)
  "state_dir": "~/.cache/kilo/session-guard",  // markers + watch.log + nudge logs
  "alert_cooldown_seconds": 1800,  // min gap between alerts for the same session
  "ignore_subagents": true,        // nudge top-level sessions only (parent_id IS NULL)
  "require_no_tui": false,         // true = skip nudging while any kilo process runs
  "run_agent": "code",             // --agent for the injected run; "none" = kilo default
  "run_auto_approve": false,       // adds --auto to the injected run (dangerous; avoid)
  "nudge_timeout_seconds": 300,    // wall-clock cap on the injected turn
  "watch_interval_seconds": 60,    // loop mode only
  "nudge_prompt": "…"              // %N% newline; %CONTEXT% %IDLE_MIN% %RESEND% %HANDOFF% %HANDOFF_DIR% %WORKSPACE_HANDOFF% %SLUG% %SESSION_ID%
}
```

### Where the nudged handoff lands (verified headless, 7.8.40)

Non-interactive `kilo run` cannot ask permission questions — `ask` is
auto-denied. Two consequences, both verified on the live db:

- The default agent (`default_agent: "ask"` in kilo.jsonc) is read-only —
  a nudge run under it cannot write anything. The guard therefore injects
  with `--agent code` (`run_agent` knob), which inherits the global
  `"edit": {"*": "allow"}` rule.
- The edit tool's `allow` covers the workspace only. The default prompt
  writes the fresh handoff to **`<session-dir>/.scratch/handoff-<slug>.md`**
  (inside the workspace — always permitted) and merely extends an existing
  `/tmp/kilo/handoff-*.md` when that path is writable. To keep the
  `/tmp/kilo` convention for fresh handoffs, add a permission rule to
  kilo.jsonc (e.g. an edit allow pattern for `/tmp/kilo/*`) or set
  `run_auto_approve: true` — not recommended.

## The SQL (for debugging or extension)

Context of a session = `tokens.total` of its LAST `step-finish` part
(= input + output + reasoning + cache.read/write of the final request —
full per-turn accounting, no grep scraping). `session.cost` is unused (0).

```sql
WITH sf AS (
  SELECT p.session_id,
         CAST(json_extract(p.data,'$.tokens.total') AS INTEGER) AS total,
         ROW_NUMBER() OVER (PARTITION BY p.session_id
                            ORDER BY p.time_updated DESC) AS rn
  FROM part p
  WHERE json_valid(p.data) AND json_extract(p.data,'$.type')='step-finish'
)
SELECT s.id, s.directory, s.slug, sf.total, s.time_updated
FROM session s JOIN sf ON sf.session_id = s.id AND sf.rn = 1
WHERE s.time_archived IS NULL          -- never touch archived sessions
  AND s.time_compacting IS NULL        -- mid-compaction is off-limits
  AND s.time_updated < :now_ms - :idle_ms * 1000
  AND sf.total >= :min_context
  AND s.parent_id IS NULL              -- top-level sessions only
ORDER BY sf.total DESC LIMIT 1;        -- the hottest idle session
```

Timestamps are ms epoch; idle = `now − time_updated/1000`. There is a
partial index `part_session_step_finish_idx` backing the `step-finish`
filter. Open the db strictly as
`sqlite3 "file:$HOME/.local/share/kilo/kilo.db?mode=ro"`.

## `kilo run` flags (verified on 7.8.40)

```
kilo run [message..] -s <session-id>   # continue THAT session non-interactively
kilo run [message..] -c                # continue the last session
  --dir <path>      run in the session's project directory
  --agent <name>    agent to use — REQUIRED for the nudge: the default
                    `ask` agent is read-only headless (verified)
  --auto            auto-approve permissions not explicitly denied (dangerous)
  --fork             fork when continuing — NOT wanted here (we continue in place)
```

The nudge runs with `--agent code` (see the permission findings above) and
is capped by `nudge_timeout_seconds`; its full output goes to
`state_dir/nudge-<sid>.log`.

## Notes & caveats

- One marker per session id (`state_dir/nudged/<sid>`): a nudged session is
  never nudged again, even if it goes idle repeatedly. Re-arm with
  `kilo-guard mark-clear <prefix>`.
- **Idle is measured on db writes, not presence.** `session.time_updated`
  only advances when a turn completes, and the VS Code extension flushes
  parts in batches — a long single turn can look silent for minutes. The
  guard therefore requires BOTH: no part write younger than
  `idle_seconds` (MAX over `part.time_updated`) AND the last flushed part
  being a `step-finish` (a turn boundary). Verified live: without these,
  the watcher fired on an actively running 323k-token session. Residual
  risk: a turn that buffers past `idle_seconds` behind a flushed
  `step-finish` can still catch one nudge (~300 tok added context, then
  the marker blocks repeats).
- If a TUI is currently attached to that session, the injected `kilo run`
  writes through a second server into the same session. The parts still
  land in the context of the next turn; set `require_no_tui: true` if you
  want the daemon to stand down while any kilo process is alive.
- `check` picks the session the way the TUI does: latest top-level session
  whose `directory` matches `$PWD` (exact match preferred over subdirs).
- Empty cron passes log nothing; `cron.log` only ever sees real errors.
- This machine: `sqlite3`/`python3`/`kilo` are not on PATH — the script
  self-resolves (`~/miniconda3/bin`, vscode-server extension glob); awk is
  mawk — the script uses none; sandbox forbids chained git — the script
  uses none.
