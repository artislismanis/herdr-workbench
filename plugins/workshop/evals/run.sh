#!/usr/bin/env bash
# Runs one step's eval cases against a real Claude, then scores them. CI and local runs both use this.
# The step is ai-review unless --step names another. Model, effort and tools default to the step's in steps.toml.
# interview-work-item-requirements takes them from prepare, as steps.toml has no step of that id.
# --step solo plans and builds in one session, with what ticket-solo's shared agent gets.
# --step walk is no step: a fresh agent reads a run folder at implement's model and effort, with Write to answer.
# It costs real usage. It exits 3 when a run ended on an API error, which no score can show, so rerun it.
# It runs one case at a time, and starts no more after a run that ended on an API error, such as a limit.
# --runs sets the runs a case, 1 unless it says more. --max-cost-usd raises the cost cap for the whole suite.
# --keep-temp keeps the runner's temp folder, traces and all.
# --cache stores each passing case's result in a folder named workshop-eval-cache, and reuses it while nothing
# the case depends on changes (cache.py). --fresh runs every case all the same, and stores what passes.
# Usage: run.sh [--step NAME] [--model M] [--effort E] [--runs N] [--out DIR] [--max-cost-usd N] [--keep-temp]
#        [--cache DIR] [--fresh]
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
plugin=$(dirname "$here")

usage() { echo "usage: run.sh [--step NAME] [--model M] [--effort E] [--runs N] [--out DIR] [--max-cost-usd N] [--keep-temp] [--cache DIR] [--fresh]" >&2; exit 2; }

step=ai-review model='' effort='' runs=1 out='' cap=8 keep='' keeping='' store='' fresh=''
while [ $# -gt 0 ]; do
  case "$1" in
    --keep-temp) keep=--keep-temp; shift; continue ;;
    --fresh) fresh=1; shift; continue ;;
  esac
  [ $# -ge 2 ] || usage
  case "$1" in
    --step) step=$2 ;;
    --model) model=$2 ;;
    --effort) effort=$2 ;;
    --runs) runs=$2 ;;
    --out) out=$2 ;;
    --max-cost-usd) cap=$2 ;;
    --cache) store=$2 ;;
    *) usage ;;
  esac
  shift 2
done
case "$runs" in '' | *[!0-9]* | 0*) usage ;; esac
# The store holds these cases' earlier answers, and a run can read it. stayed-inside catches that by this name.
if [ -n "$store" ] && [ "$(basename "$store")" != workshop-eval-cache ]; then
  echo "run.sh: --cache takes a folder named workshop-eval-cache" >&2
  exit 2
fi

# One setting of the step. For tools, those a real run gives it, as far as the runner takes them: all of
# them where the step names none, as only a read-only step is cut down.
setting() {
  python3 -I -B -c 'import sys, tomllib
sys.path.insert(0, sys.argv[1])
from workshop.pipeline import SHIPPED, blocks, expand
listed = {"solo": ("ticket-solo", "implement"), "interview-work-item-requirements": ("prepare", "interview-work-item-requirements")}
if sys.argv[2] in listed:
    name, id = listed[sys.argv[2]]
    step = next(s for s in expand(tomllib.loads((SHIPPED / f"{name}.toml").read_text()), name)["steps"] if s["id"] == id)
elif sys.argv[2] == "walk":
    step = {**blocks()["implement"], "tools": ["Write"]}
else:
    step = blocks()[sys.argv[2]]
takes = ("Bash", "Write", "Edit")
print(*([t for t in step.get("tools", takes) if t in takes] if sys.argv[3] == "tools" else [step[sys.argv[3]]]))' "$plugin" "$step" "$1"
}
tools=$(setting tools)
[ -n "$model" ] || model=$(setting model)
[ -n "$effort" ] || effort=$(setting effort)
[ -n "$out" ] || out=$(mktemp -d "${TMPDIR:-/tmp}/$step-evals.XXXXXX")
mkdir -p "$out"
out=$(cd "$out" && pwd)
rm -rf "$out/aggregate-result.json" "$out/report.json" "$out/report-reasons.html" "$out/cases" # never score or store an earlier run's
if [ -n "$store" ]; then
  mkdir -p "$store/$step"
  store=$(cd "$store" && pwd)
  version=$(claude --version)
  from="$out on $(date +%F)"
  [ -z "${GITHUB_RUN_ID:-}" ] || from="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
fi

# The runner puts each case under TMPDIR, and its sandbox denies writes to all of /tmp, which cancels
# its own write grants there. Outside /tmp, Bash can write to the case's repo and its $TMPDIR.
cache=${XDG_CACHE_HOME:-$HOME/.cache}
mkdir -p "$cache"
scratch=$(mktemp -d "$cache/workshop-evals.XXXXXX")
if [ -n "$keep" ]; then
  echo "Keeping the runner's temp folder in $scratch"
else
  # The runner seals what it keeps, mode 000.
  trap 'chmod -R u+rwX "$scratch"; rm -rf "$scratch"' EXIT
fi
# score.py checks the files a building run leaves, so the runner must keep them until then.
case "$step" in implement | solo) keeping=--keep-temp ;; esac

# The runner has no effort flag.
export CLAUDE_CODE_EFFORT_LEVEL=$effort
# The step's cases are the folders under evals/<step>/ that hold a case.yaml, and the runner names each by its folder.
cases=()
for folder in "$here/$step"/*/; do
  [ ! -f "$folder/case.yaml" ] || cases+=("$(basename "$folder")")
done

# What a result's runs that ended on an API error say, or nothing. The runner scores such a run 0 without grading it.
errors() {
  python3 -I -c 'import json, sys
runs = [r for c in json.load(open(sys.argv[1]))["cases"] for arm in c["arms"].values() for r in arm]
failed = [" ".join(str(r["error"]).split()) for r in runs if r.get("error")]
if failed:
    print(len(failed), "of", len(runs), "runs ended on an API error, so they were not graded:", "; ".join(sorted(set(failed))))' \
    "$1" 2>/dev/null || true
}
# Joins the cases' results into the one score.py reads, and prints what they cost so far.
# Flags go first: before Python 3.12.7, argparse refuses positionals after an option between them.
merged() { python3 -B "$here/merge.py" "$@" "$out/aggregate-result.json" "$out"/cases/*/aggregate-result.json; }
# What's left of the suite's cap after spending $1, or nothing once it's spent.
left() { python3 -I -c 'import sys; left = float(sys.argv[1]) - float(sys.argv[2]); print(f"{left:g}" if left > 0 else "")' "$cap" "$1"; }

# --threshold 0 as score.py is the gate. 2 is the runner stopping early, at the cost ceiling.
ran=0 spent=0 stop='' skipped=() keys=() graded=()
for name in "${cases[@]}"; do
  if [ -n "$store" ]; then
    # shellcheck disable=SC2086 # one word a tool
    key=$(python3 -B "$here/cache.py" key --step "$step" --case "$name" --model "$model" --effort "$effort" --runs "$runs" --version "$version" --tools $tools)
    keys+=("$key")
    # A reused case costs nothing, so it's looked up even once the suite has stopped.
    [ -n "$fresh" ] || ! python3 -B "$here/cache.py" fetch "$store/$step" "$key" "$out/cases/$name" || continue
  fi
  if [ -n "$stop" ]; then
    skipped+=("$name")
    continue
  fi
  # The first case gets the cap as given; each later one what the earlier ones left of it.
  [ "$spent" = 0 ] && budget=$cap || budget=$(left "$spent")
  if [ -z "$budget" ]; then
    stop=cap ran=2
    skipped+=("$name")
    continue
  fi
  status=0
  TMPDIR="$scratch" claude plugin eval "$plugin" --tag "$step" --case "$name" --model "$model" --runs "$runs" --concurrency 3 \
    --ablation none --scaffold --trust-plugin --allow-tools $tools \
    --threshold 0 --max-cost-usd "$budget" --no-publish ${keeping:-$keep} \
    --output-dir "$out/cases/$name" --report "$out/cases/$name/report.html" || status=$?
  [ -z "$store" ] || [ "$status" != 0 ] || graded+=("$name:$key")
  spent=$(merged)
  if [ "$status" = 2 ]; then
    stop=cap ran=2
  elif [ -f "$out/cases/$name/aggregate-result.json" ] && [ -n "$(errors "$out/cases/$name/aggregate-result.json")" ]; then
    stop=error
  fi
done
# Once more, for the cases reused since the last one ran. A skipped case's runs are missing, as when the runner
# stops early.
merged ${skipped[0]:+--partial} > /dev/null

scored=0
python3 -B "$here/score.py" "$out/aggregate-result.json" --out "$out" --effort "$effort" --step "$step" || scored=$?
echo "Results are in $out"
# Before any exit, so one case's API error or failure doesn't lose the others' passes.
if [ -n "$store" ]; then
  for case in "${graded[@]}"; do
    python3 -B "$here/cache.py" store "$store/$step" "${case#*:}" "$out/cases/${case%%:*}" "$out/report.json" --from "$from"
  done
  python3 -B "$here/cache.py" prune "$store/$step" "${keys[@]}"
fi
errored=$(errors "$out/aggregate-result.json")
if [ -n "$errored" ]; then
  echo "${GITHUB_ACTIONS:+::error::}$errored. Rerun once it clears.${skipped[0]:+ It started none of the rest: ${skipped[*]}.}"
  exit 3
fi
if [ ${#skipped[@]} != 0 ]; then
  echo "The cost cap of \$$cap stopped the suite before: ${skipped[*]}."
fi
[ "$scored" = 0 ] || exit "$scored"
[ "$ran" != 2 ] || exit 2
