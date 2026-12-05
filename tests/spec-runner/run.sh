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

# ==========================================================================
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
printf 'Ticket: x\nFiles: x\nTests: x\nTurns: 41 (budget 50)\nDeviations: None\n' > "$r"
spec accept feat 01 "$r"
check "Turns with a second number reads the first (bug 3)" 'code_is 0 && [[ -z "$ERR" ]]'
printf 'Ticket: x\nFiles: x\nTests: x\nTurns: 60 (budget 50)\nDeviations: None\n' > "$r"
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

# ==========================================================================
printf '\n%d passed, %d failed (runner bash: %s)\n' "$pass" "$fail" "$("$RUNNER_BASH" -c 'echo $BASH_VERSION')"
(( fail == 0 ))
