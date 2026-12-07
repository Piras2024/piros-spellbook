#!/usr/bin/env bash
# End-to-end tests for skills/engineering/implement-spec/scripts/spec.
#
# Every case builds a throwaway git repo, drives the runner the way an
# orchestrator would, and checks git, the ticket files, and (GitHub cases)
# the fake tracker's state. Nothing touches the network: GitHub cases put
# tests/spec-runner/fake-gh first on PATH.
#
# usage: tests/spec-runner/run.sh            run with `bash` from PATH
#        RUNNER_BASH=/bin/bash tests/...     run the runner under another bash
# needs: git, jq, perl

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
SPEC="$REPO/skills/engineering/implement-spec/scripts/spec"
RUNNER_BASH="${RUNNER_BASH:-bash}"
WORK="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/spec-tests.XXXXXX")" && pwd -P)"
trap 'rm -rf "$WORK"' EXIT

export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.invalid
export GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.invalid
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
# Keep the developer's own user config out of the tests.
export XDG_CONFIG_HOME="$WORK/xdg"
unset SPEC_RUNNER_USER_CONFIG

pass=0; fail=0; case_name=""
OUT=""; ERR=""; CODE=0

spec() { # spec ARGS...: runs the runner, captures OUT / ERR / CODE
  local o="$WORK/.out" e="$WORK/.err"
  "$RUNNER_BASH" "$SPEC" "$@" > "$o" 2> "$e"; CODE=$?
  OUT="$(cat "$o")"; ERR="$(cat "$e")"
}
ok()   { pass=$((pass + 1)); printf 'ok   %s: %s\n' "$case_name" "$1"; }
bad()  { fail=$((fail + 1)); printf 'FAIL %s: %s\n' "$case_name" "$1"; printf '     exit=%s\n     stdout: %s\n     stderr: %s\n' "$CODE" "$OUT" "$ERR"; }
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }
code_is()  { [[ "$CODE" == "$1" ]]; }
out_has()  { [[ "$OUT" == *"$1"* ]]; }
err_has()  { [[ "$ERR" == *"$1"* ]]; }
status_line() { grep -m1 'Status' "$1" | sed -E 's/.*:[*]*[[:space:]]*//'; }

new_repo() { # new_repo NAME -> cd into a fresh repo with one commit on main
  local d="$WORK/$1"
  mkdir -p "$d" && cd "$d" || exit 1
  git init -q . && git checkout -q -b main
  echo seed > seed.txt && git add seed.txt && git commit -qm seed
}

ticket() { # ticket SLUG FILE-BASE BLOCKED-BY [STATUS]
  mkdir -p ".scratch/$1/issues"
  cat > ".scratch/$1/issues/$2.md" <<EOF
# ${2%%-*}: ${2#*-}

**Status:** ${4:-ready-for-agent}
**Blocked by:** $3

**What to build:** something small.
EOF
}

implement() { # implement SLUG KEY FILE [TURNS]: commit in the worktree, write the report
  local wt=".spec-worktrees/$1/$2"
  (cd "$wt" && echo "$2" > "$3" && git add "$3" && git commit -qm "$2")
  mkdir -p ".scratch/$1/reports"
  printf 'Ticket: %s\nFiles: %s\nTests: 1 passed\nTurns: %s\nDeviations: None\n' \
    "$2" "$3" "${4:-5}" > ".scratch/$1/reports/$2-report.md"
}

# ===================================================================
case_name="local-happy-path"
new_repo local1
ticket feat 01-base "None (can start immediately)"
ticket feat 02-next "01"
ticket feat 03-last "01, 02"

spec init feat
check "init creates integration/feat" 'code_is 0 && git show-ref --verify --quiet refs/heads/integration/feat'
spec frontier feat
check "frontier is only the unblocked ticket" '[[ "$OUT" == "01-base" ]]'
spec claim feat 02
check "claiming a blocked ticket is refused" 'code_is 1 && err_has "not on the frontier"'
spec claim feat 01
check "claim prints the worktree" 'code_is 0 && out_has ".spec-worktrees/feat/01-base"'
check "claim sets Status: claimed, keeps the bold markup" 'grep -q "^\*\*Status:\*\* claimed$" .scratch/feat/issues/01-base.md'
check "claim branch is scoped by feature" 'git show-ref --verify --quiet refs/heads/ticket/feat/01'
check "worktree dir is git-excluded" 'grep -qxF "/.spec-worktrees/" .git/info/exclude && [[ -z "$(git status --porcelain)" || "$(git status --porcelain)" != *spec-worktrees* ]]'
implement feat 01-base a.txt
spec status feat
check "status lists 3 tickets, no report rows" '[[ $(printf "%s\n" "$OUT" | grep -cE "^0[0-9]-") == 3 ]] && ! out_has "report "'
spec integrate feat 01
check "integrate succeeds once the report exists (bug 1)" 'code_is 0 && out_has "resolved: 01-base"'
check "ticket 01 resolved on disk" '[[ "$(status_line .scratch/feat/issues/01-base.md)" == resolved ]]'
check "integration branch has a.txt" 'git cat-file -e integration/feat:a.txt'
spec frontier feat
check "frontier moves to 02 only" '[[ "$OUT" == "02-next" ]]'
spec claim feat 2
implement feat 02-next b.txt
spec integrate feat 02-next
check "unpadded id and full file name both resolve" 'code_is 0'
spec frontier feat
check "frontier moves to 03" '[[ "$OUT" == "03-last" ]]'
spec claim feat 03
spec prune feat
check "prune keeps the integration worktree while a ticket is claimed" 'out_has "kept: 1 ticket(s) still claimed" && out_has "pruned 2"'
implement feat 03-last c.txt
spec integrate feat 03
spec frontier feat
check "frontier empty when all resolved" 'code_is 0 && [[ -z "$OUT" ]]'
spec pr-body feat
check "pr-body lists the landed tickets" 'out_has "- 01-base: base" && out_has "- 03-last: last" && ! out_has "Not landed"'
spec prune feat
check "prune removes every worktree when nothing is claimed" 'out_has "integration worktree removed" && [[ -z "$(ls .spec-worktrees/feat 2>/dev/null)" ]]'
check "ticket branches kept as history" 'git show-ref --verify --quiet refs/heads/ticket/feat/03'

# ==========================================================================
case_name="legacy-report-next-to-ticket"
new_repo local2
ticket feat 01-base "None"
spec claim feat 01
(cd .spec-worktrees/feat/01-base && echo x > x && git add x && git commit -qm x)
printf 'Ticket: 01\nFiles: x\nTests: ok\nTurns: 3\nDeviations: None\n' > .scratch/feat/issues/01-base-report.md
spec status feat
check "a v1 report file is not listed as a ticket (bug 1)" '[[ $(printf "%s\n" "$OUT" | grep -c "^01-") == 1 ]]'
spec integrate feat 01
check "a v1 report next to the ticket is still accepted" 'code_is 0'

# ==========================================================================
case_name="two-features-same-number"
new_repo local3
ticket feat 01-a "None"
ticket other 01-b "None"
spec claim feat 01
spec claim other 01
check "ticket 01 of a second feature can be claimed (bug 2)" 'code_is 0 && git show-ref --verify --quiet refs/heads/ticket/other/01'

# ==========================================================================
case_name="report-validation"
new_repo local4
ticket feat 01-a "None"
spec claim feat 01
r="$WORK/r.md"
printf 'Ticket: x\nFiles: x\nTests: x\nTurns: 31 (budget 40)\nDeviations: None\n' > "$r"
spec accept feat 01 "$r"
check "Turns with a second number reads the first (bug 3)" 'code_is 0 && [[ -z "$ERR" ]]'
printf 'Ticket: x\nFiles: x\nTests: x\nTurns: 60 (budget 40)\nDeviations: None\n' > "$r"
spec accept feat 01 "$r"
check "Turns over budget is rejected with exit 3" 'code_is 3 && err_has "Turns: 60 outside"'
printf 'Ticket: x\nFiles: x\nTests: x\n**Turns:** 7\nDeviations: None\n' > "$r"
spec accept feat 01 "$r"
check "bold field markup is accepted" 'code_is 0'
printf 'Ticket: x\nFiles: x\nTurns: 7\nDeviations: None\n' > "$r"
spec accept feat 01 "$r"
check "missing Tests: field is rejected" 'code_is 3 && err_has "Tests:"'
printf 'Ticket: x\nFiles: x\nTests:\nTurns: 7\nDeviations: None\n' > "$r"
spec accept feat 01 "$r"
check "empty field is rejected" 'code_is 3'
{ printf 'Ticket: x\nFiles: x\nTests: x\nTurns: 7\nDeviations: None\n'; seq 1 40; } > "$r"
spec accept feat 01 "$r"
check "report over max_report_lines is rejected" 'code_is 3 && err_has "max_report_lines"'
spec integrate feat 01
check "integrate without a report is exit 3, ticket stays claimed" 'code_is 3 && [[ "$(status_line .scratch/feat/issues/01-a.md)" == claimed ]]'

# ==========================================================================
case_name="run-from-worktree"
new_repo local5
ticket feat 01-a "None"
ticket feat 02-b "01"
spec claim feat 01
cd .spec-worktrees/feat/01-a
spec status feat
check "status works from inside a ticket worktree (bug 4)" 'code_is 0 && out_has "01-a"'
spec brief feat 01
check "brief gives absolute paths in the main checkout" 'out_has "report:    $WORK/local5/.scratch/feat/reports/01-a-report.md" && out_has "worktree:  $WORK/local5/.spec-worktrees/feat/01-a"'
check "brief carries the report format itself, so no implementer reads CONTRACT.md" '! out_has "contract:" && ! out_has "CONTRACT.md" && out_has "Ticket:" && out_has "Files:" && out_has "Tests:" && out_has "Turns:" && out_has "Deviations:" && out_has "Notes:"'
# A report written by filling in the brief's own format lines must validate.
printf '%s\n' "$OUT" | sed -n '/^report format:/,/^[a-z]*:  /p' | grep -E '^ +[A-Z][a-z]+:' | sed -E 's/^ +//; s/<[^>]*>/x/g; s/^Turns: .*/Turns: 5/' > "$WORK/brief-report.md"
spec accept feat 01 "$WORK/brief-report.md"
check "a report filled in from the brief's format validates" 'code_is 0 && [[ "$(wc -l < "$WORK/brief-report.md" | tr -d " ")" -ge 5 ]]'
cd "$WORK/local5"

# ==========================================================================
case_name="blocker-edges"
new_repo local6
ticket feat 01-a "None"
ticket feat 02-b "Base setup"
ticket feat 03-c "01 (the OAuth2 one)"
ticket feat 04-d "09"
cat > .scratch/feat/issues/05-e.md <<'EOF'
# 05: no edge line
**Status:** ready-for-agent
EOF
spec frontier feat
check "title-only blocker keeps the ticket off the frontier (point 5)" '! out_has "02-b" && err_has "02-b: '"'"'Blocked by: Base setup'"'"'"'
check "prose with digits is not read as edges" '! out_has "03-c" && err_has "03-c"'
check "missing blocker ticket is reported" '! out_has "04-d" && err_has "blocked by missing ticket 9"'
check "missing Blocked-by line is a contract violation" '! out_has "05-e" && err_has "05-e: no '"'"'Blocked by:'"'"' line"'
check "the valid ticket is still on the frontier" '[[ "$OUT" == "01-a" ]]'
spec status feat
check "status marks bad edges INVALID" '[[ "$(printf "%s\n" "$OUT" | grep -c INVALID)" == 3 ]]'

# ==========================================================================
case_name="merge-conflict"
new_repo local7
ticket feat 01-a "None"
ticket feat 02-b "None"
spec claim feat 01; spec claim feat 02
implement feat 01-a same.txt
implement feat 02-b same.txt
spec integrate feat 01
spec integrate feat 02
check "conflict exits 2 and leaves the ticket claimed" 'code_is 2 && err_has "resolve in" && [[ "$(status_line .scratch/feat/issues/02-b.md)" == claimed ]]'
(cd .spec-worktrees/feat/_integration && echo merged > same.txt && git add same.txt && git commit -qm "merge 02")
spec integrate feat 02
check "rerun after the merger commits resolves the ticket" 'code_is 0 && [[ "$(git show integration/feat:same.txt)" == merged ]]'

# ==========================================================================
case_name="spawn-wall-cap"
new_repo local8
ticket feat 01-a "None"
mkdir -p .scratch/feat
cat > .scratch/feat/spec-runner.jsonc <<'EOF'
{
  "max_wall_seconds": 1,
  "spawn_command": "echo id={id} branch={branch} report={report}; sleep 30"
}
EOF
spec spawn feat 01
check "spawn refuses an unclaimed ticket" 'code_is 1 && err_has "claim the ticket first"'
spec claim feat 01
start=$(date +%s); spec spawn feat 01; took=$(( $(date +%s) - start ))
check "spawn substitutes placeholders" 'out_has "id=01 branch=ticket/feat/01 report=$WORK/local8/.scratch/feat/reports/01-a-report.md"'
check "spawn is killed at max_wall_seconds with exit 124 (point 7)" 'code_is 124 && (( took < 10 ))'
cfg_check="$(PATH="/usr/bin:/bin" "$RUNNER_BASH" "$SPEC" spawn feat 01 2>&1; echo "exit=$?")"
CODE="${cfg_check##*exit=}"; OUT="$cfg_check"; ERR=""
check "cap also holds without timeout/gtimeout (perl fallback)" 'code_is 124'

# ==========================================================================
case_name="config-json-escapes"
new_repo local10
ticket feat 01-a "None"
mkdir -p .scratch/feat
cat > .scratch/feat/spec-runner.jsonc <<'EOF'
{
  "spawn_command": "printf '%s|' \"a b\" 'c\\d' \"{id}\""
}
EOF
spec claim feat 01
spec spawn feat 01
check "JSON escapes in a command template are undone (\\\" and \\\\)" 'code_is 0 && [[ "$OUT" == "a b|c\d|01|" ]]'

# ==========================================================================
case_name="ticket-name-with-space"
new_repo local11
ticket feat 01-a "None"
printf '**Status:** ready-for-agent\n**Blocked by:** None\n' > ".scratch/feat/issues/02-b c.md"
spec frontier feat
check "a ticket file name with a space is skipped with a warning" '[[ "$OUT" == "01-a" ]] && err_has "02-b c.md: ticket file names must not contain spaces"'

case_name="config-and-errors"
new_repo local9
ticket feat 01-a "None"
mkdir -p .scratch && printf '{\n  "main_branch": "trunk", // comment\n  "branch_prefix": "t/"\n}\n' > .scratch/spec-runner.jsonc
spec init feat
check "missing main branch names the config key" 'code_is 1 && err_has "set main_branch"'
git branch trunk
spec claim feat 01
check "repo config applies (branch prefix, main branch)" 'code_is 0 && git show-ref --verify --quiet refs/heads/t/feat/01'
spec status nope
check "unknown slug explains both trackers" 'code_is 1 && err_has "--github-parent"'
spec status "../x"
check "path-like slug is refused" 'code_is 1 && err_has "invalid feature slug"'

# ==========================================================================
# spec run: the orchestrator-free driver, with tests/spec-runner/fake-agent
# standing in for the implementer and merger agents.

AGENT="$HERE/fake-agent"
run_config() { # run_config SLUG PARALLEL [EXTRA-JSON-LINES]
  mkdir -p ".scratch/$1"
  {
    printf '{\n  "max_parallel": %s,\n  "poll_seconds": 0.2,\n  "max_wall_seconds": 5,\n' "$2"
    printf '  "spawn_command": "%s implement {id} {worktree} {report}",\n' "$AGENT"
    printf '%s\n' "${3:-}"
    printf '  "max_report_lines": 30\n}\n'
  } > ".scratch/$1/spec-runner.jsonc"
}
plan() { export FAKE_AGENT_PLAN="$WORK/plan-$case_name"; printf '%s\n' "$@" > "$FAKE_AGENT_PLAN"; }
max_concurrency() { awk '$1 == "start" { c++; if (c > m) m = c } $1 == "end" { c-- } END { print m + 0 }' "$FAKE_AGENT_LOG"; }
events() { cat .scratch/"$1"/runs/*/events.log; }
before() { # before SLUG A B: first event matching A comes before first matching B
  local a b
  a="$(events "$1" | grep -n -m1 -- "$2" | cut -d: -f1)"; b="$(events "$1" | grep -n -m1 -- "$3" | cut -d: -f1)"
  [[ -n "$a" && -n "$b" ]] && (( a < b ))
}
int_clean() { [[ -z "$(git -C ".spec-worktrees/$1/_integration" status --porcelain 2>/dev/null)" ]] && ! [[ -f "$(git -C ".spec-worktrees/$1/_integration" rev-parse --git-dir)/MERGE_HEAD" ]]; }

case_name="run-diamond"
new_repo run1
ticket feat 01-a "None"
ticket feat 02-b "01"
ticket feat 03-c "01"
ticket feat 04-d "02, 03"
ticket feat 05-e "None"
ticket feat 06-f "None"
run_config feat 2
plan
export FAKE_AGENT_LOG="$WORK/agent-$case_name.log"; : > "$FAKE_AGENT_LOG"
spec run feat
check "run lands the whole graph and exits 0" 'code_is 0 && out_has "every ticket is resolved"'
check "every ticket resolved on disk" '[[ $(grep -l "Status:\*\* resolved" .scratch/feat/issues/*.md | wc -l | tr -d " ") == 6 ]]'
check "integration branch has every ticket's file" '(for i in 01 02 03 04 05 06; do git cat-file -e integration/feat:t-$i.txt || exit 1; done)'
check "blockers land before their dependants start" 'before feat "resolved 01-a" "started 02-b" && before feat "resolved 01-a" "started 03-c" && before feat "resolved 02-b" "started 04-d" && before feat "resolved 03-c" "started 04-d"'
check "never more than max_parallel at once, and it does run in parallel" '[[ "$(max_concurrency)" == 2 ]]'
check "run logs each implementer" '[[ -f "$(ls -d .scratch/feat/runs/*/ | head -n1)01-a.log" ]]'
check "run lock released" '[[ ! -d .scratch/feat/runs/.lock ]]'

case_name="run-parallel-flag"
new_repo run2
for i in 1 2 3 4; do ticket feat "0$i-x$i" "None"; done
run_config feat 1
plan
export FAKE_AGENT_LOG="$WORK/agent-$case_name.log"; : > "$FAKE_AGENT_LOG"
# Work long enough that all four overlap even on a slow CI machine, where
# claiming tickets one by one takes a while.
FAKE_AGENT_SLEEP=3 spec run feat --parallel 4
check "--parallel overrides max_parallel" 'code_is 0 && [[ "$(max_concurrency)" == 4 ]]'
spec run feat --parallel 0
check "--parallel 0 is refused" 'code_is 1 && err_has "positive whole number"'

case_name="run-parks-and-continues"
new_repo run3
ticket feat 01-a "None"
ticket feat 02-b "01"
ticket feat 03-c "None"
ticket feat 04-d "None"
ticket feat 05-e "None"
ticket feat 06-f "None"
ticket feat 07-g "Base setup"
ticket feat 08-h "None" needs-info
run_config feat 3
plan "01 bigturns" "04 fail" "05 slow" "06 noreport"
FAKE_AGENT_LOG="" spec run feat
check "run exits 4 when tickets need a human" 'code_is 4 && out_has "needs a human"'
check "over-budget report parks the ticket with the reason" 'out_has "01-a  report rejected: Turns: 99"'
check "its dependant is reported as never reached" 'out_has "02-b  never reached"'
check "failed implementer parked with its exit code" 'out_has "04-d  implementer exited 7"'
check "timed-out implementer parked" 'out_has "05-e  implementer hit max_wall_seconds=5"'
check "missing report parked" 'out_has "06-f  report rejected: missing report"'
check "invalid edge and triage status explained" 'out_has "07-g  invalid edge" && out_has "08-h  status '"'"'needs-info'"'"'"'
check "independent work still lands" '[[ "$(status_line .scratch/feat/issues/03-c.md)" == resolved ]] && git cat-file -e integration/feat:t-03.txt'
check "parked tickets stay claimed, unmerged" '[[ "$(status_line .scratch/feat/issues/01-a.md)" == claimed ]] && ! git cat-file -e integration/feat:t-01.txt 2>/dev/null'

case_name="run-reset-and-resume"
spec reset feat 01
check "reset puts the ticket back to ready, branch and worktree gone" 'code_is 0 && [[ "$(status_line .scratch/feat/issues/01-a.md)" == ready-for-agent ]] && ! git show-ref --verify --quiet refs/heads/ticket/feat/01 && [[ ! -d .spec-worktrees/feat/01-a ]]'
spec reset feat 03
check "reset refuses a resolved ticket" 'code_is 1 && err_has "only a claimed ticket"'
# 06 committed but wrote no report: write it by hand, as a human would, and let run resume it
printf 'Ticket: 06\nFiles: t-06.txt\nTests: ok\nTurns: 3\nDeviations: None\n' > .scratch/feat/reports/06-f-report.md
for i in 04 05; do spec reset feat "$i"; done
plan
FAKE_AGENT_LOG="" spec run feat
check "rerun resumes a claimed ticket that has a report" 'events feat | grep -q "resume 06-f" && [[ "$(status_line .scratch/feat/issues/06-f.md)" == resolved ]]'
check "rerun lands the reset tickets and their dependants" '[[ "$(status_line .scratch/feat/issues/01-a.md)" == resolved && "$(status_line .scratch/feat/issues/02-b.md)" == resolved && "$(status_line .scratch/feat/issues/05-e.md)" == resolved ]]'
check "only the human-only tickets remain" 'code_is 4 && out_has "07-g" && out_has "08-h" && ! out_has "01-a  " && ! out_has "06-f  "'

case_name="run-conflict-no-merger"
new_repo run4
ticket feat 01-a "None"
ticket feat 02-b "None"
run_config feat 2
plan "01 conflict" "02 conflict"
FAKE_AGENT_LOG="" spec run feat
check "a conflict without merge_command parks one ticket" 'code_is 4 && out_has "merge conflict with the integration branch"'
check "the integration worktree is left clean (merge aborted)" 'int_clean feat'
check "the other conflicting ticket landed" '[[ $(grep -l "Status:\*\* resolved" .scratch/feat/issues/*.md | wc -l | tr -d " ") == 1 ]]'

case_name="run-conflict-merger"
new_repo run5
ticket feat 01-a "None"
ticket feat 02-b "None"
ticket feat 03-c "01, 02"
run_config feat 2 '  "merge_command": "'"$AGENT"' merge {integration}",'
plan "01 conflict" "02 conflict"
FAKE_AGENT_LOG="" spec run feat
check "merge_command resolves the conflict and the run finishes" 'code_is 0 && events feat | grep -q "running merge_command"'
check "resolution is on the integration branch and the dependant landed" '[[ "$(git show integration/feat:shared.txt)" == merged ]] && git cat-file -e integration/feat:t-03.txt'

case_name="run-merger-fails"
new_repo run6
ticket feat 01-a "None"
ticket feat 02-b "None"
run_config feat 2 '  "merge_command": "'"$AGENT"' merge {integration}",'
plan "01 conflict" "02 conflict"
FAKE_AGENT_MERGE_FAIL=1 FAKE_AGENT_LOG="" spec run feat
check "a failing merge_command parks the ticket, merge aborted" 'code_is 4 && out_has "merge_command failed" && int_clean feat'

case_name="run-notes"
new_repo run9
ticket feat 01-a "None"
ticket feat 02-b "None"
ticket feat 03-c "None"
ticket feat 04-d "None"
ticket feat 05-e "None"
run_config feat 3
plan "01 notes" "02 deviates" "03 none" "04 bigturns,notes"
FAKE_AGENT_LOG="" spec run feat
check "run summary lists implementer notes and deviations" 'out_has "notes from implementers" && out_has "01-a  note: NOTE-01" && out_has "02-b  deviation: DEV-02"'
check "None (any punctuation) and silent tickets stay out of the summary" '! out_has "03-c  note" && ! out_has "05-e  "'
check "a parked ticket's notes are shown too" 'code_is 4 && out_has "04-d  note: NOTE-04"'
check "notes are kept in the run's event log" 'events feat | grep -q "01-a  note: NOTE-01"'
spec notes feat
check "spec notes lists every ticket's notes" 'code_is 0 && [[ "$(printf "%s\n" "$OUT" | wc -l | tr -d " ")" == 3 ]] && out_has "04-d  note: NOTE-04"'
spec pr-body feat
check "pr-body carries a Notes from implementers section" 'out_has "## Notes from implementers" && out_has "- 01-a note: NOTE-01" && out_has "- 02-b deviation: DEV-02"'
new_repo run9b
ticket feat 01-a "None"
run_config feat 1
plan "01 ok"
FAKE_AGENT_LOG="" spec run feat
check "no notes, no notes section" 'code_is 0 && ! out_has "notes from implementers"'
spec pr-body feat
check "pr-body without notes has no section" '! out_has "Notes from implementers"'
spec notes feat
check "spec notes prints nothing when there are none" 'code_is 0 && [[ -z "$OUT" ]]'
r="$WORK/r6.md"
printf 'Ticket: x\nFiles: x\nTests: x\nTurns: 3\nDeviations: None\nNotes: check the width example\n' > "$r"
spec accept feat 01 "$r"
check "a six-field report with Notes: validates" 'code_is 0'

case_name="run-summary-and-review"
new_repo run10
ticket feat 01-a "None"
ticket feat 02-b "01"
run_config feat 2 '  "review_command": "'"$AGENT"' review {spec} {base} {integration_branch}",'
plan "01 notes"
FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | grep -v review | tail -n1)"; rundir="${rundir%/}"
check "a full run reviews once and prints both paths" 'code_is 0 && out_has "review: done: $WORK/run10/$rundir/review.md" && out_has "summary: $WORK/run10/$rundir/summary.md"'
check "review.md is the review_command's stdout, stderr kept apart" 'grep -q "^# Review of integration/feat against main for spec $WORK/run10/.scratch/feat/spec.md" "$rundir/review.md" && grep -q "review stderr line" "$rundir/review.log" && ! grep -q "stderr" "$rundir/review.md"'
check "the review saw the integration tip with every ticket" 'grep -qx "HEAD=$(git rev-parse integration/feat)" "$rundir/review.md" && grep -qx "FILES=2" "$rundir/review.md"'
check "the review worktree is cleaned up" '[[ ! -d "$rundir/review-worktree" ]] && ! git worktree list | grep -q review-worktree'
check "summary.md has result, landed tickets, notes and review" 'grep -q "every ticket is resolved\*\* (exit 0); 2 resolved" "$rundir/summary.md" && grep -q "^- 01-a a$" "$rundir/summary.md" && grep -q "^- 01-a note: NOTE-01" "$rundir/summary.md" && grep -q "^- done: .*review.md" "$rundir/summary.md"'
check "summary.md tells you what is next" 'grep -q "spec pr-body feat" "$rundir/summary.md"'
spec review feat
check "spec review runs it on demand" 'code_is 0 && out_has "review: done:" && out_has "-review/review.md"'

case_name="run-review-skips-and-failures"
new_repo run11
ticket feat 01-a "None"
ticket feat 02-b "None"
run_config feat 2 '  "review_command": "'"$AGENT"' review {spec} {base} {integration_branch}",'
plan "02 fail"
FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "no review when tickets need a human" 'code_is 4 && [[ ! -f "$rundir/review.md" ]] && grep -q "skipped: not every ticket is resolved" "$rundir/summary.md"'
check "summary.md lists what needs a human, like the terminal" 'out_has "summary: " && grep -q "^- 02-b: implementer exited 7" "$rundir/summary.md" && grep -q "need a human\*\* (exit 4); 1 resolved" "$rundir/summary.md" && grep -q "spec reset feat <id>" "$rundir/summary.md"'
spec reset feat 02; plan
FAKE_AGENT_LOG="" spec run feat --no-review
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "--no-review skips it" 'code_is 0 && grep -q "skipped: --no-review" "$rundir/summary.md" && [[ ! -f "$rundir/review.md" ]]'
FAKE_AGENT_REVIEW_FAIL=1 spec review feat
check "a failing review_command is reported with its exit code" 'code_is 1 && err_has "review_command exited 3"'
FAKE_AGENT_REVIEW_COMMIT=1 spec review feat
tip="$(git rev-parse integration/feat)"
check "a review that commits is discarded, branch untouched" 'code_is 0 && out_has "made commits, which were discarded" && ! git cat-file -e integration/feat:sneaky.txt 2>/dev/null'

case_name="run-review-not-configured"
new_repo run12
ticket feat 01-a "None"
run_config feat 1
plan
FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "without review_command the run still finishes, and says so" 'code_is 0 && out_has "review: not configured" && grep -q "not configured (set review_command)" "$rundir/summary.md"'
spec review feat
check "spec review without review_command fails clearly" 'code_is 1 && err_has "set review_command"'

case_name="run-token-usage"
new_repo run13
ticket feat 01-a "None"
ticket feat 02-b "None"
ticket feat 03-c "01, 02"
run_config feat 2 '  "merge_command": "'"$AGENT"' merge {integration}",
  "review_command": "'"$AGENT"' review \"{spec}\" {base} {integration_branch}",'
plan "01 conflict" "02 conflict"
FAKE_AGENT_JSON=1 FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
tsv="$rundir/usage.tsv"
check "usage.tsv has implementers, the merger and the reviewer" 'code_is 0 && [[ "$(cut -f1 "$tsv" | sort | uniq -c | tr -s " " | tr "\n" ";")" == " 3 implementer; 1 merger; 1 reviewer; 1 role;" ]]'
check "numbers come from the top-level usage, not from strings or nested objects" 'grep -qxF "$(printf "implementer\t01-a\t1\t10\t1000\t2000\t100\t0.10\t1\tm1+m2")" "$tsv"'
check "the merger row is attributed to its ticket" 'grep -q "$(printf "^merger\t0[12]-[ab]\t7\t70\t")" "$tsv"'
check "terminal prints the run total" 'out_has "tokens: \$2.20 across 5 agent run(s)"'
check "summary.md has the token table with a total row" 'grep -q "^## Token usage" "$rundir/summary.md" && grep -q "| implementer | 03-c | m1+m2 | 3 | 30 | 3.0k | 6.0k | 300 | \$0.30 | 3s |" "$rundir/summary.md" && grep -q "| \*\*total\*\* | 5 agent run(s) |  | 22 | 220 | 22.0k | 44.0k | 2.2k | \*\*\$2.20\*\* | 22s |" "$rundir/summary.md"'
check "events show cost and turns per implementer" 'events feat | grep -q "finished 03-c (\$0.30, 3 turns)"'
check "a JSON review becomes readable review.md, raw kept in review.json" 'grep -qxF -- "- \"quoted\" finding one" "$rundir/review.md" && grep -q "\"type\":\"result\"" "$rundir/review.json"'
FAKE_AGENT_JSON=1 FAKE_AGENT_JSON_SLASH=1 spec review feat
rtsv="$(ls -d .scratch/feat/runs/*-review/ | tail -n1)usage.tsv"
check "a slash-command session (zeros in usage) is read from modelUsage" 'code_is 0 && grep -qxF "$(printf "reviewer\t-\t0\t90\t9000\t18000\t900\t0.90\t9\tm1+m2")" "$rtsv"'
spec review feat
check "spec review reports its own tokens" 'FAKE_AGENT_JSON=1 spec review feat; code_is 0 && out_has "tokens: \$0.90 across 1 agent run(s)"'

case_name="run-token-usage-absent"
new_repo run14
ticket feat 01-a "None"
run_config feat 1
plan
FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "without JSON output: no usage.tsv, no tokens line, summary says how to enable" 'code_is 0 && [[ ! -f "$rundir/usage.tsv" ]] && ! out_has "tokens:" && grep -q "output-format json" "$rundir/summary.md"'

case_name="run-turn-cap"
# The turn budget comes from the agent's measured num_turns when there is one,
# not from the Turns: it writes about itself.
new_repo run15
ticket feat 01-a "None"
ticket feat 02-b "None"
ticket feat 03-c "None"
ticket feat 04-d "None"
ticket feat 05-e "None"
run_config feat 2
plan "01 capped" "02 longrun" "03 noturns" "04 bigturns" "05 ok"
FAKE_AGENT_JSON=1 FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "an implementer stopped at --max-turns is parked as a turn cap, not as a crash" 'code_is 4 && out_has "01-a" && events feat | grep -q "parked 01-a: implementer hit the turn cap after 41 turns (max_turns_per_ticket=40): split the ticket"'
check "the capped implementer's tokens are still recorded" 'grep -q "$(printf "^implementer\t01-a\t41\t")" "$rundir/usage.tsv"'
check "a real num_turns over budget parks the ticket even when the report claims fewer" 'events feat | grep -q "parked 02-b: implementer took 99 turns > max_turns_per_ticket=40: split the ticket"'
check "the over-budget ticket is not merged" '! git -C .spec-worktrees/feat/_integration ls-files | grep -qx t-02.txt'
check "with a measured count, a report without Turns: is accepted" 'events feat | grep -q "resolved 03-c"'
check "with a measured count, a wrong self-reported Turns: 99 does not reject" 'events feat | grep -q "resolved 04-d"'
check "the rest of the graph lands" 'events feat | grep -q "resolved 05-e"'
new_repo run15b
ticket feat 01-a "None"
run_config feat 1
plan "01 noturns"
FAKE_AGENT_LOG="" spec run feat
check "without a measured count, Turns: is still required" 'code_is 4 && events feat | grep -q "parked 01-a: report rejected: report missing or empty .Turns:. field"'
spec reset feat 01
FAKE_AGENT_JSON=1 FAKE_AGENT_JSON_SLASH=1 FAKE_AGENT_LOG="" spec run feat
check "num_turns 0 (slash-command session) counts as unmeasured, so Turns: is required" 'code_is 4 && grep -q "finished 01-a (\$0.10, 0 turns)" "$(ls -d .scratch/feat/runs/*/ | tail -n1)events.log" && grep -q "parked 01-a: report rejected: report missing or empty .Turns:. field" "$(ls -d .scratch/feat/runs/*/ | tail -n1)events.log"'
new_repo run15c
ticket feat 01-a "None"
ticket feat 02-b "None"
run_config feat 2 '  "merge_command": "'"$AGENT"' merge {integration}",'
plan "01 conflict" "02 conflict"
FAKE_AGENT_JSON=1 FAKE_AGENT_MERGE_CAPPED=1 FAKE_AGENT_LOG="" spec run feat
check "a merger stopped at its turn cap is named as such" 'code_is 4 && events feat | grep -q "merge conflict; the merger hit its turn cap" && int_clean feat'
printf 'Ticket: 01\nFiles: x\nTests: 1 passed\nDeviations: None\n' > "$WORK/noturns-report.md"
spec accept feat 01 "$WORK/noturns-report.md"
check "spec accept without a measured count rejects a report with no Turns:" 'code_is 3'
SPEC_REAL_TURNS=7 spec accept feat 01 "$WORK/noturns-report.md"
check "spec accept with SPEC_REAL_TURNS accepts it" 'code_is 0'

case_name="run-agent-stdin"
# claude -p appends piped stdin to its prompt: no agent may inherit the
# runner's stdin (in the fill loop that is the list of frontier tickets).
new_repo run16
ticket feat 01-a "None"
ticket feat 02-b "None"
ticket feat 03-c "None"
ticket feat 04-d "None"
run_config feat 2 '  "merge_command": "'"$AGENT"' merge {integration}",
  "review_command": "'"$AGENT"' review \"{spec}\" {base} {integration_branch}",'
plan "01 conflict" "02 conflict"
export FAKE_AGENT_STDIN_DIR="$WORK/stdin-run16"; mkdir -p "$FAKE_AGENT_STDIN_DIR"
FAKE_AGENT_LOG="" spec run feat < "$WORK/plan-$case_name"
check "every implementer, the merger and the reviewer ran" 'code_is 0 && [[ "$(ls "$FAKE_AGENT_STDIN_DIR" | grep -c implement-)" == 4 ]] && ls "$FAKE_AGENT_STDIN_DIR" | grep -q merge- && ls "$FAKE_AGENT_STDIN_DIR" | grep -q review-'
check "no agent received anything on stdin" '[[ -z "$(cat "$FAKE_AGENT_STDIN_DIR"/*)" ]]'
unset FAKE_AGENT_STDIN_DIR

case_name="run-opencode"
# opencode run --format json prints step events, no result line, and exits 0
# at its step cap. The runner reads usage, measured turns and the cap from it.
new_repo run17
ticket feat 01-a "None"
ticket feat 02-b "None"
run_config feat 2 '  "max_turns_per_ticket": 5,'
plan "01 capped" "02 noturns"
FAKE_AGENT_JSON=opencode FAKE_CAP=5 FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "opencode: a run that used every allowed step is parked as the turn cap, though it exited 0" 'code_is 4 && events feat | grep -q "parked 01-a: implementer hit the turn cap after 5 turns (max_turns_per_ticket=5): split the ticket"'
check "opencode: usage sums step_finish tokens (reasoning counts as output), not tool output" 'grep -qxF "$(printf "implementer\t02-b\t2\t400\t20\t200\t44\t0.004\t2\t-")" "$rundir/usage.tsv"'
check "opencode: measured steps stand in for Turns:, so a report without it lands" 'events feat | grep -q "finished 02-b (\$0.00, 2 turns)" && events feat | grep -q "resolved 02-b"'
new_repo run17b
ticket feat 01-a "None"
plan
run_config feat 1 '  "review_command": "'"$AGENT"' review \"{spec}\" {base} {integration_branch}",'
FAKE_AGENT_JSON=opencode FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "opencode: review.md is the last step's text, the raw events kept in review.json" 'code_is 0 && grep -qxF -- "- \"quoted\" finding one" "$rundir/review.md" && grep -q "\"type\":\"step_finish\"" "$rundir/review.json"'
check "opencode: the reviewer gets a usage row" 'grep -q "$(printf "^reviewer\t-\t9\t")" "$rundir/usage.tsv"'
unset FAKE_AGENT_PLAN

case_name="run-quota"
# quota_command runs at the start and the end of spec run; summary.md and the
# terminal show before, after, and what this run used.
new_repo run18
ticket feat 01-a "None"
# A value may hold // (a URL, a quoted "//"); a comment after it is dropped.
run_config feat 1 '  "quota_command": "'"$AGENT"' quota https://quota.example/v1/usage \"x // y\"", // the gateway'
export FAKE_QUOTA_STATE="$WORK/quota-run18" FAKE_QUOTA_ARGS="$WORK/quota-args-run18"
FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "summary.md has a quota table: before, after, this run" 'code_is 0 && grep -q "^## Quota" "$rundir/summary.md" && grep -qxF "| daily | 1.5% | 2% | +0.5% |" "$rundir/summary.md" && grep -qxF "| monthly | 30% | 30.5% | +0.5% |" "$rundir/summary.md"'
check "lines that are not label: number are ignored" '! grep -q "not a quota line" "$rundir/summary.md"'
check "the terminal prints the quota line" 'out_has "quota: daily 1.5% -> 2% (+0.5%), monthly 30% -> 30.5% (+0.5%)"'
check "quota_command ran exactly twice" '[[ "$(cat "$FAKE_QUOTA_STATE")" == 2 ]]'
check "a // inside a config string is kept, a // comment after it is dropped" '[[ "$(cat "$FAKE_QUOTA_ARGS")" == "https://quota.example/v1/usage|x // y" ]]'
new_repo run18b
ticket feat 01-a "None"
run_config feat 1 '  "quota_command": "'"$AGENT"' quota",'
FAKE_QUOTA_FAIL=1 FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "a failing quota_command does not fail the run, and says where to look" 'code_is 0 && grep -q "not measured: quota_command failed" "$rundir/summary.md" && grep -q "quota service down" "$rundir/quota.log"'
new_repo run18c
ticket feat 01-a "None"
run_config feat 1
FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "without quota_command there is no quota section or line" 'code_is 0 && ! grep -q "^## Quota" "$rundir/summary.md" && ! out_has "quota:"'
unset FAKE_QUOTA_STATE FAKE_QUOTA_ARGS

case_name="run-model"
# {model} in the agent commands comes from model / merge_model / review_model,
# and usage.tsv records which model each agent ran.
new_repo run19
ticket feat 01-a "None"
ticket feat 02-b "None"
run_config feat 2 '  "model": "prov/big",
  "merge_model": "prov/merger",
  "review_model": "prov/reviewer",
  "merge_command": "'"$AGENT"' merge {integration} {model}",
  "review_command": "'"$AGENT"' review \"{spec}\" {base} {integration_branch} {model}",'
sed -i.bak 's|{report}",|{report} {model}",|' .scratch/feat/spec-runner.jsonc
plan "01 conflict" "02 conflict"
export FAKE_MODEL_LOG="$WORK/models-run19"
FAKE_AGENT_JSON=opencode FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "each role gets its own model through {model}" 'code_is 0 && [[ "$(sort -u "$FAKE_MODEL_LOG" | tr "\n" ";")" == "implement prov/big;merge prov/merger;review prov/reviewer;" ]]'
check "usage.tsv records the model of every agent" '[[ "$(cut -f1,10 "$rundir/usage.tsv" | sort -u | tr "\t\n" " ;")" == "implementer prov/big;merger prov/merger;reviewer prov/reviewer;role model;" ]]'
check "the summary token table has a Model column" 'grep -q "^| Agent | Ticket | Model | Turns |" "$rundir/summary.md" && grep -q "^| implementer | 0[12]-[ab] | prov/big | 1 |" "$rundir/summary.md"'
new_repo run19b
ticket feat 01-a "None"
run_config feat 1 '  "model": "prov/only",
  "review_command": "'"$AGENT"' review \"{spec}\" {base} {integration_branch} {model}",'
: > "$FAKE_MODEL_LOG"
FAKE_AGENT_LOG="" spec run feat
check "review_model falls back to model" 'code_is 0 && grep -qx "review prov/only" "$FAKE_MODEL_LOG"'
new_repo run19c
ticket feat 01-a "None"
run_config feat 1
sed -i.bak 's|{report}",|{report} {model}",|' .scratch/feat/spec-runner.jsonc
: > "$FAKE_MODEL_LOG"
FAKE_AGENT_LOG="" spec run feat
check "{model} without a model stops spec run before any agent starts" 'code_is 1 && err_has "spawn_command uses {model}" && [[ ! -s "$FAKE_MODEL_LOG" ]]'
unset FAKE_MODEL_LOG

case_name="user-config"
# A user config holds settings shared by every repo; repo and feature configs override it.
new_repo user1
ticket feat 01-a "None"
mkdir -p "$XDG_CONFIG_HOME/spec-runner"
printf '{\n  // shared by every repo\n  "model": "prov/user",\n  "max_turns_per_ticket": 7\n}\n' > "$XDG_CONFIG_HOME/spec-runner/spec-runner.jsonc"
spec brief feat 01
check "the user config applies when the repo sets nothing" 'code_is 0 && out_has "at most 7 turns"'
printf '{\n  "max_turns_per_ticket": 9\n}\n' > .scratch/spec-runner.jsonc
spec brief feat 01
check "the repo config overrides the user config" 'out_has "at most 9 turns"'
printf '{\n  "max_turns_per_ticket": 11\n}\n' > .scratch/feat/spec-runner.jsonc
spec brief feat 01
check "the feature config overrides both" 'out_has "at most 11 turns"'
rm .scratch/spec-runner.jsonc .scratch/feat/spec-runner.jsonc
printf '{\n  "max_turns_per_ticket": 13\n}\n' > "$WORK/other-user.jsonc"
SPEC_RUNNER_USER_CONFIG="$WORK/other-user.jsonc" spec brief feat 01
check "SPEC_RUNNER_USER_CONFIG points at another user config" 'out_has "at most 13 turns"'
# A shared spawn_command cannot hard-code the slug or where the runner lives.
printf '{\n  "spawn_command": "printf \\"%%s %%s\\" {slug} {runner} > %s/placeholders"\n}\n' "$WORK" > "$XDG_CONFIG_HOME/spec-runner/spec-runner.jsonc"
spec claim feat 01
spec spawn feat 01
check "{slug} and {runner} name the spec and the runner script" '[[ "$(cat "$WORK/placeholders")" == "feat $SPEC" ]]'
rm -r "$XDG_CONFIG_HOME/spec-runner"
# "preset" loads a config shipped with the skill under every config file, so a
# user config can hold only the models. The opencode preset's implementer command
# reaches opencode with the brief, the model, and a valid inline agent capped at the budget.
mkdir -p "$XDG_CONFIG_HOME/spec-runner" "$WORK/oc-bin"
printf '{\n  "preset": "opencode",\n  "model": "provider/implementer-model"\n}\n' > "$XDG_CONFIG_HOME/spec-runner/spec-runner.jsonc"
printf '#!/bin/bash\nprintf "%%s\\n" "$@" > "%s/oc-args"\njq -c . <<<"$OPENCODE_CONFIG_CONTENT" > "%s/oc-config"\n' "$WORK" "$WORK" > "$WORK/oc-bin/opencode"
chmod +x "$WORK/oc-bin/opencode"
new_repo user2
ticket feat 01-a "None"
spec claim feat 01
PATH="$WORK/oc-bin:$PATH" spec spawn feat 01
check "the opencode preset's spawn_command reaches opencode with the model and the brief" 'grep -qx "provider/implementer-model" "$WORK/oc-args" && grep -q "^report format:" "$WORK/oc-args" && grep -qx "spec-implementer" "$WORK/oc-args"'
check "the opencode preset's inline agent is valid JSON capped at the turn budget" '[[ "$(cat "$WORK/oc-config")" == "{\"agents\":{\"spec-implementer\":{\"description\":\"spec runner implementer\",\"mode\":\"primary\",\"steps\":40}}}" ]]'
for k in merge_command review_command fix_command; do
  check "the opencode preset sets $k with {model}" 'grep -q "^  \"$k\": \".*opencode run .*-m {model}" "$REPO/skills/engineering/implement-spec/presets/opencode.jsonc"'
done
# Any config file overrides the preset, key by key.
printf '{\n  "spawn_command": "printf mine > %s/mine"\n}\n' "$WORK" > .scratch/spec-runner.jsonc
spec reset feat 01 >/dev/null 2>&1; spec claim feat 01
PATH="$WORK/oc-bin:$PATH" spec spawn feat 01
check "a config file's spawn_command overrides the preset's" '[[ "$(cat "$WORK/mine")" == "mine" ]]'
rm .scratch/spec-runner.jsonc
printf '{\n  "preset": "nope"\n}\n' > .scratch/spec-runner.jsonc
spec brief feat 01
check "an unknown preset stops the runner and names the presets" 'code_is 1 && err_has "unknown preset '"'"'nope'"'"'" && err_has "opencode"'
rm .scratch/spec-runner.jsonc
rm -r "$XDG_CONFIG_HOME/spec-runner"
case_name="run-double-review"
# Two reviews with different models, then one fix round on the integration
# branch, guarded by test_command and never repeated.
dr_config() { # dr_config: two reviewers, a fixer and a test_command
  run_config feat 1 '  "model": "prov/impl",
  "review_models": "prov/glm, prov/ds",
  "fix_model": "prov/fixer",
  "review_command": "'"$AGENT"' review \"{spec}\" {base} {integration_branch} {model}",
  "fix_command": "'"$AGENT"' fix {integration} {review} {model} {reviews}",
  "test_command": "test ! -f broken.txt",'
}
export FAKE_MODEL_LOG="$WORK/models-run20"
new_repo run20
ticket feat 01-a "None"
ticket feat 02-b "None"
dr_config
FAKE_AGENT_JSON=opencode FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "each review model writes its own review" 'code_is 0 && grep -qx "MODEL=prov/glm" "$rundir/review-1.md" && grep -qx "MODEL=prov/ds" "$rundir/review-2.md"'
check "the fixer reads both reviews and writes the consolidated review.md" 'grep -qx "from: review-1.md review-2.md" "$rundir/review.md"'
check "the fix lands on the integration branch" 'git cat-file -e integration/feat:fixed.txt'
check "usage has both reviewers and the fixer, each with its model" '[[ "$(awk -F "\t" "\$1 != \"implementer\" && NR > 1 { print \$1, \$10 }" "$rundir/usage.tsv" | sort | tr "\n" ";")" == "fixer prov/fixer;reviewer prov/ds;reviewer prov/glm;" ]]'
check "the summary lists both reviews and the fix" 'grep -q "^- review 1 (prov/glm): done" "$rundir/summary.md" && grep -q "^- review 2 (prov/ds): done" "$rundir/summary.md" && grep -q "^- fix (prov/fixer): applied 1 commit(s); test_command passed" "$rundir/summary.md"'
check "the fixer runs exactly once" '[[ "$(grep -c "^fix " "$FAKE_MODEL_LOG")" == 1 ]]'
new_repo run20b
ticket feat 01-a "None"
dr_config
FAKE_FIX_MODE=break FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "a fix that breaks test_command is rolled back, and the run still exits 0" 'code_is 0 && ! git cat-file -e integration/feat:broken.txt 2>/dev/null && grep -q "^- fix (prov/fixer): discarded: test_command failed after the fix" "$rundir/summary.md"'
new_repo run20c
ticket feat 01-a "None"
dr_config
FAKE_FIX_MODE=fail FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "a failing fixer is rolled back" 'code_is 0 && ! git cat-file -e integration/feat:fixed.txt 2>/dev/null && grep -q "^- fix (prov/fixer): discarded: fix_command exited 5" "$rundir/summary.md"'
new_repo run20d
ticket feat 01-a "None"
dr_config
FAKE_FIX_MODE=junk FAKE_AGENT_LOG="" spec run feat
check "files the fixer left uncommitted are removed, its commits kept" 'code_is 0 && git cat-file -e integration/feat:fixed.txt && int_clean feat'
new_repo run20e
ticket feat 01-a "None"
dr_config
: > "$FAKE_MODEL_LOG"
FAKE_AGENT_REVIEW_FAIL=1 FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "with no successful review the fix is skipped" 'code_is 0 && grep -q "^- fix (prov/fixer): skipped: no review succeeded" "$rundir/summary.md" && ! grep -q "^fix " "$FAKE_MODEL_LOG"'
spec review feat
check "spec review alone runs one review per review model, and no fix" 'code_is 0 && out_has "review 1 (prov/glm): done" && out_has "review 2 (prov/ds): done" && ! grep -q "^fix " "$FAKE_MODEL_LOG"'
# One review model and a fix round: the review must not be the fixer's {review}.
new_repo run20f
ticket feat 01-a "None"
run_config feat 1 '  "model": "prov/impl",
  "review_model": "prov/glm",
  "fix_model": "prov/fixer",
  "review_command": "'"$AGENT"' review \"{spec}\" {base} {integration_branch} {model}",
  "fix_command": "'"$AGENT"' fix {integration} {review} {model} {reviews}",'
FAKE_AGENT_JSON=opencode FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "with one review and a fix round the review is review-1.md, kept apart from the fixer's review.md" 'code_is 0 && grep -qx "MODEL=prov/glm" "$rundir/review-1.md" && grep -qx "from: review-1.md" "$rundir/review.md"'
new_repo run20g
ticket feat 01-a "None"
dr_config
: > "$FAKE_MODEL_LOG"
FAKE_AGENT_REVIEW_NONE=1 FAKE_AGENT_JSON=opencode FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "when every review says None the fix round is skipped" 'code_is 0 && grep -q "^- fix (prov/fixer): skipped: every review found nothing" "$rundir/summary.md" && ! grep -q "^fix " "$FAKE_MODEL_LOG"'
new_repo run20h
ticket feat 01-a "None"
run_config feat 1 '  "model": "prov/impl",
  "review_model": "prov/glm",
  "review_command": "'"$AGENT"' review \"{spec}\" {base} {integration_branch} {model}",'
FAKE_AGENT_LOG="" spec run feat
rundir="$(ls -d .scratch/feat/runs/*/ | tail -n1)"; rundir="${rundir%/}"
check "without a fix round a single review is still review.md" 'code_is 0 && grep -qx "MODEL=prov/glm" "$rundir/review.md" && [[ ! -e "$rundir/review-1.md" ]]'
unset FAKE_MODEL_LOG

case_name="run-guards"
new_repo run7
ticket feat 01-a "None"
spec run feat
check "run without spawn_command explains what to set" 'code_is 1 && err_has "spec run needs spawn_command"'
run_config feat 1
mkdir -p .scratch/feat/runs/.lock
sleep 30 & sleeper=$!
printf '%s\n' "$sleeper" > .scratch/feat/runs/.lock/pid
spec run feat
check "a second concurrent run is refused" 'code_is 1 && err_has "another spec run is active"'
kill "$sleeper" 2>/dev/null; wait "$sleeper" 2>/dev/null
spec run feat
check "a stale lock (dead pid) is taken over" 'code_is 0'

case_name="run-interrupt"
new_repo run8
ticket feat 01-a "None"
run_config feat 1
plan "01 slow"
FAKE_AGENT_LOG="" "$RUNNER_BASH" "$SPEC" run feat > "$WORK/int.out" 2>&1 & runner=$!
for _ in $(seq 1 50); do grep -q "started 01-a" "$WORK/int.out" 2>/dev/null && break; sleep 0.1; done
sleep 0.5; kill -TERM "$runner"; wait "$runner"; CODE=$?; OUT="$(cat "$WORK/int.out")"; ERR=""
sleep 1
check "TERM stops the run with 130 and says how to resume" 'code_is 130 && out_has "interrupted"'
check "no implementer survives the interrupt" '! pgrep -f "fake-agent implement 01" >/dev/null'
check "the ticket stays claimed, lock released" '[[ "$(status_line .scratch/feat/issues/01-a.md)" == claimed && ! -d .scratch/feat/runs/.lock ]]'

# ==========================================================================
# GitHub tracker, against the fake gh
export PATH="$HERE/fake-gh:$PATH"

gh_state() { # gh_state JSON: fresh fake-gh state with this issues.json
  export FAKE_GH_STATE="$WORK/gh-$1"
  mkdir -p "$FAKE_GH_STATE"; printf '%s\n' "$2" > "$FAKE_GH_STATE/issues.json"
  printf 'ready-for-agent\nneeds-triage\n' > "$FAKE_GH_STATE/labels.txt"
}
labels_of() { jq -r --argjson n "$1" '.[] | select(.number == $n) | .labels | join(",")' "$FAKE_GH_STATE/issues.json"; }
gh_implement() { # gh_implement SLUG N FILE
  (cd ".spec-worktrees/$1/$2" && echo "$2" > "$3" && git add "$3" && git commit -qm "#$2")
  mkdir -p ".scratch/$1/reports"
  printf 'Ticket: #%s\nFiles: %s\nTests: 1 passed\nTurns: 4\nDeviations: None\n' "$2" "$3" > ".scratch/$1/reports/$2-report.md"
}

case_name="github-happy-path"
new_repo gh1
gh_state gh1 '[
 {"number":10,"title":"Spec: login","body":"the spec","state":"OPEN","labels":["ready-for-agent"],"sub_issues":[11,12,13]},
 {"number":11,"title":"Session store","body":"What to build","state":"OPEN","labels":["ready-for-agent"]},
 {"number":12,"title":"Login form","body":"Native edge only","state":"OPEN","labels":["ready-for-agent"],"blocked_by":[11]},
 {"number":13,"title":"Logout","body":"**Blocked by:** #12\r\nbody text","state":"OPEN","labels":["ready-for-agent"]},
 {"number":14,"title":"Audit log","body":"Part of #10\nBlocked by: None","state":"OPEN","labels":["ready-for-agent"]},
 {"number":15,"title":"Unrelated","body":"Part of #100","state":"OPEN","labels":["ready-for-agent"]},
 {"number":16,"title":"Triage me","body":"Part of #10","state":"OPEN","labels":["needs-triage"]}
]'
spec init feat --github-parent 10
check "init records the spec issue and finds sub-issues + 'Part of' tickets" 'code_is 0 && out_has "spec issue #10, 5 ticket(s)" && grep -q "\"github_parent\": 10" .scratch/feat/spec-runner.jsonc'
check "init creates the claimed and resolved labels" 'grep -qx claimed "$FAKE_GH_STATE/labels.txt" && grep -qx resolved "$FAKE_GH_STATE/labels.txt"'
spec frontier feat
check "frontier: unblocked tickets only (native edge, body edge, triage)" '[[ "$OUT" == $'"'"'11\n14'"'"' ]]'
spec claim feat 11
check "claim swaps ready-for-agent for claimed" 'code_is 0 && [[ "$(labels_of 11)" == claimed ]]'
spec brief feat 11
check "brief points at the issue and the spec issue" 'out_has "ticket:    #11" && out_has "spec:      #10"'
gh_implement feat 11 s.txt
spec integrate feat 11
check "integrate merges and labels resolved" 'code_is 0 && [[ "$(labels_of 11)" == resolved ]] && git cat-file -e integration/feat:s.txt'
check "integrate posts the report as a comment" 'grep -q "Turns: 4" "$FAKE_GH_STATE/comments/11.md"'
check "issue stays open until the PR merges" '[[ "$(jq -r ".[] | select(.number==11) | .state" "$FAKE_GH_STATE/issues.json")" == OPEN ]]'
spec frontier feat
check "an open but resolved blocker unblocks mid-run (docs' known problem)" '[[ "$OUT" == $'"'"'12\n14'"'"' ]]'
spec claim feat 12; gh_implement feat 12 f.txt; spec integrate feat 12
spec frontier feat
check "body 'Blocked by: #12' edge (with CRLF) is honoured" '[[ "$OUT" == $'"'"'13\n14'"'"' ]]'
spec status feat
check "status shows titles, edges and reports" 'out_has "#12" && out_has "Login form" && out_has "#16" && out_has "needs-triage"'
spec pr-body feat
check "pr-body closes exactly the resolved tickets" 'out_has "Implements #10." && out_has "Closes #11" && out_has "Closes #12" && ! out_has "Closes #13" && out_has "#16 Triage me (needs-triage)"'

case_name="github-closed-and-fallbacks"
new_repo gh2
gh_state gh2 '[
 {"number":20,"title":"Spec","body":"","state":"OPEN","labels":[],"sub_issues":[21,22,23]},
 {"number":21,"title":"Done","body":"","state":"CLOSED","stateReason":"COMPLETED","labels":[]},
 {"number":22,"title":"Dropped","body":"","state":"CLOSED","stateReason":"NOT_PLANNED","labels":[]},
 {"number":23,"title":"A","body":"Blocked by: #21","state":"OPEN","labels":["ready-for-agent"]},
 {"number":24,"title":"B","body":"Part of #20\nBlocked by: #22","state":"OPEN","labels":["ready-for-agent"]},
 {"number":25,"title":"C","body":"Part of #20\nBlocked by: the session work","state":"OPEN","labels":["ready-for-agent"]}
]'
spec init feat --github-parent 20
spec frontier feat
check "closed-completed blocker counts as resolved; closed-not-planned does not" '[[ "$OUT" == 23 ]]'
check "title-only GitHub edge is refused" 'err_has "25: '"'"'Blocked by: the session work'"'"'"'
FAKE_GH_NO_SUBISSUES=1 FAKE_GH_NO_DEPS=1 spec frontier feat
check "repos without sub-issue/dependency APIs fall back to 'Part of' lines" 'code_is 0 && [[ "$OUT" == "" ]] && err_has "25:"'
FAKE_GH_FAIL=1 spec frontier feat
check "an unauthenticated gh fails loudly, not with an empty frontier" 'code_is 1 && err_has "cannot list the tickets"'
spec init feat --github-parent 99
check "re-init with a different spec issue is refused" 'code_is 1 && err_has "already names github_parent 20"'
spec claim feat abc
check "non-numeric GitHub id is refused" 'code_is 1 && err_has "issue numbers"'

case_name="github-run"
new_repo gh3
gh_state gh3 '[
 {"number":30,"title":"Spec","body":"","state":"OPEN","labels":[],"sub_issues":[31,32,33]},
 {"number":31,"title":"A","body":"","state":"OPEN","labels":["ready-for-agent"]},
 {"number":32,"title":"B","body":"","state":"OPEN","labels":["ready-for-agent"],"blocked_by":[31]},
 {"number":33,"title":"C","body":"Blocked by: #32","state":"OPEN","labels":["ready-for-agent"]}
]'
spec init feat --github-parent 30
cat > .scratch/spec-runner.jsonc <<EOF
{
  "poll_seconds": 0.2,
  "spawn_command": "$AGENT implement {id} {worktree} {report}"
}
EOF
cat > .scratch/spec-runner.jsonc <<EOF
{
  "poll_seconds": 0.2,
  "spawn_command": "$AGENT implement {id} {worktree} {report}",
  "review_command": "$AGENT review \\"{spec}\\" {base} {integration_branch}"
}
EOF
unset FAKE_AGENT_PLAN; FAKE_AGENT_LOG="" spec run feat
check "run drives a GitHub chain to the end" 'code_is 0 && [[ "$(labels_of 31),$(labels_of 32),$(labels_of 33)" == "resolved,resolved,resolved" ]]'
check "each GitHub ticket got its report comment" '(for n in 31 32 33; do [[ -f "$FAKE_GH_STATE/comments/$n.md" ]] || exit 1; done)'
check "brief tells implementers about Notes:" 'spec brief feat 31; out_has "Notes: <None, or what a reviewer should know"'
check "GitHub review gets the spec issue as {spec}, summary uses #N" 'grep -q "for spec #30" .scratch/feat/runs/*/review.md && grep -q "^- #31 A$" .scratch/feat/runs/*/summary.md'
check "issues stay open for the PR to close" '[[ "$(jq -r "[.[] | select(.number > 30) | .state] | unique | join(\",\")" "$FAKE_GH_STATE/issues.json")" == OPEN ]]'

# ==========================================================================
printf '\n%d passed, %d failed (runner bash: %s)\n' "$pass" "$fail" "$("$RUNNER_BASH" -c 'echo $BASH_VERSION')"
(( fail == 0 ))
