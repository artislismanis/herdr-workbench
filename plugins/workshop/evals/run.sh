#!/usr/bin/env bash
# Runs one step's eval cases against a real Claude, then scores them. CI and local runs both use this.
# The step is ai-review unless --step names another. Model, effort and tools default to the step's in steps.toml.
# It costs real usage. It exits 3 when a run ended on an API error, which no score can show, so rerun it.
# --max-cost-usd raises the runner's cost cap for one run. --keep-temp keeps its temp folder, traces and all.
# Usage: run.sh [--step NAME] [--model M] [--effort E] [--out DIR] [--max-cost-usd N] [--keep-temp]
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
plugin=$(dirname "$here")

usage() { echo "usage: run.sh [--step NAME] [--model M] [--effort E] [--out DIR] [--max-cost-usd N] [--keep-temp]" >&2; exit 2; }

step=ai-review model='' effort='' out='' cap=8 keep='' keeping=''
while [ $# -gt 0 ]; do
  case "$1" in
    --keep-temp) keep=--keep-temp; shift; continue ;;
  esac
  [ $# -ge 2 ] || usage
  case "$1" in
    --step) step=$2 ;;
    --model) model=$2 ;;
    --effort) effort=$2 ;;
    --out) out=$2 ;;
    --max-cost-usd) cap=$2 ;;
    *) usage ;;
  esac
  shift 2
done

# One setting of the step. For tools, those a real run gives it, as far as the runner takes them: all of
# them where the step names none, as only a read-only step is cut down.
setting() {
  python3 -I -c 'import sys, tomllib
step = tomllib.load(open(sys.argv[1], "rb"))["step"][sys.argv[2]]
takes = ("Bash", "Write", "Edit")
print(*([t for t in step.get("tools", takes) if t in takes] if sys.argv[3] == "tools" else [step[sys.argv[3]]]))' "$plugin/steps.toml" "$step" "$1"
}
tools=$(setting tools)
[ -n "$model" ] || model=$(setting model)
[ -n "$effort" ] || effort=$(setting effort)
[ -n "$out" ] || out=$(mktemp -d "${TMPDIR:-/tmp}/$step-evals.XXXXXX")
mkdir -p "$out"
out=$(cd "$out" && pwd)
rm -f "$out/aggregate-result.json" # never score an earlier run's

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
# score.py checks the files an implement run leaves, so the runner must keep them until then.
[ "$step" != implement ] || keeping=--keep-temp

# The runner has no effort flag.
export CLAUDE_CODE_EFFORT_LEVEL=$effort
# --threshold 0 as score.py is the gate. 2 is the runner stopping early, at the cost ceiling.
ran=0
TMPDIR="$scratch" claude plugin eval "$plugin" --tag "$step" --model "$model" --runs 3 --concurrency 3 \
  --ablation none --scaffold --trust-plugin --allow-tools $tools \
  --threshold 0 --max-cost-usd "$cap" --no-publish ${keeping:-$keep} \
  --output-dir "$out" --report "$out/report.html" || ran=$?

scored=0
python3 -B "$here/score.py" "$out/aggregate-result.json" --out "$out" --effort "$effort" --step "$step" || scored=$?
echo "Results are in $out"
# The runner scores a run that ended on an API error 0 without grading it.
errored=$(python3 -I -c 'import json, sys
runs = [r for c in json.load(open(sys.argv[1]))["cases"] for arm in c["arms"].values() for r in arm]
failed = [" ".join(str(r["error"]).split()) for r in runs if r.get("error")]
if failed:
    print(len(failed), "of", len(runs), "runs ended on an API error, so they were not graded:", "; ".join(sorted(set(failed))))' \
  "$out/aggregate-result.json" 2>/dev/null) || true
if [ -n "$errored" ]; then
  echo "${GITHUB_ACTIONS:+::error::}$errored. Rerun once it clears."
  exit 3
fi
[ "$scored" = 0 ] || exit "$scored"
[ "$ran" != 2 ] || exit 2
