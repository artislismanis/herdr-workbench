#!/usr/bin/env bash
# Runs the eval cases against a real Claude, then scores them. CI and local runs both use this.
# Model and effort default to the ai-review step's in steps.toml. It costs real usage.
# --max-cost-usd raises the runner's cost cap for one run. --keep-temp keeps its temp folder, traces and all.
# Usage: run.sh [--model M] [--effort E] [--out DIR] [--max-cost-usd N] [--keep-temp]
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
plugin=$(dirname "$here")

usage() { echo "usage: run.sh [--model M] [--effort E] [--out DIR] [--max-cost-usd N] [--keep-temp]" >&2; exit 2; }

model='' effort='' out='' cap=8 keep=''
while [ $# -gt 0 ]; do
  case "$1" in
    --keep-temp) keep=--keep-temp; shift; continue ;;
  esac
  [ $# -ge 2 ] || usage
  case "$1" in
    --model) model=$2 ;;
    --effort) effort=$2 ;;
    --out) out=$2 ;;
    --max-cost-usd) cap=$2 ;;
    *) usage ;;
  esac
  shift 2
done

setting() {
  python3 -I -c 'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb"))["step"]["ai-review"][sys.argv[2]])' "$plugin/steps.toml" "$1"
}
# The tools a review gets in a real run, as far as the runner takes them.
tools=$(python3 -I -c 'import sys, tomllib; print(*(t for t in tomllib.load(open(sys.argv[1], "rb"))["step"]["ai-review"]["tools"] if t in ("Bash", "Write", "Edit")))' "$plugin/steps.toml")
[ -n "$model" ] || model=$(setting model)
[ -n "$effort" ] || effort=$(setting effort)
[ -n "$out" ] || out=$(mktemp -d "${TMPDIR:-/tmp}/ai-review-evals.XXXXXX")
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
  trap 'rm -rf "$scratch"' EXIT
fi

# The runner has no effort flag.
export CLAUDE_CODE_EFFORT_LEVEL=$effort
# --threshold 0 as score.py is the gate. 2 is the runner stopping early, at the cost ceiling.
ran=0
TMPDIR="$scratch" claude plugin eval "$plugin" --model "$model" --runs 3 --concurrency 3 \
  --ablation none --scaffold --trust-plugin --allow-tools $tools \
  --threshold 0 --max-cost-usd "$cap" --no-publish $keep \
  --output-dir "$out" --report "$out/report.html" || ran=$?

scored=0
python3 -B "$here/score.py" "$out/aggregate-result.json" --out "$out" --effort "$effort" || scored=$?
echo "Results are in $out"
[ "$scored" = 0 ] || exit "$scored"
[ "$ran" != 2 ] || exit 2
