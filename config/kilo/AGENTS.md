# Global ground rules

## Session economics (measured 2026-12-04: probes on this provider)

- Prefix cache survives ~60s idle fully, then expires progressively
  between ~2 and ~10 min; after that only the first ~19k tokens stay
  cached. A 5-minute pause in a 130k-token session re-sent 131k tokens
  at full price. Therefore: when work will pause more than ~2 minutes,
  write a short handoff file and start a new session instead of
  resuming the old one.
- Don't reopen a long session "just to check something": read the
  tracker/handoff files directly instead — that's ~10k tokens vs a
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
