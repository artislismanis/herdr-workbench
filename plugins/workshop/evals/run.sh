#!/usr/bin/env bash
# Runs the eval cases against a real Claude, then scores them. CI and local runs both use this.
# Model and effort default to the ai-review step's in steps.toml. It costs real usage.
# Usage: run.sh [--model M] [--effort E] [--out DIR]
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
plugin=$(dirname "$here")

usage() { echo "usage: run.sh [--model M] [--effort E] [--out DIR]" >&2; exit 2; }

model='' effort='' out=''
while [ $# -gt 0 ]; do
  [ $# -ge 2 ] || usage
  case "$1" in
    --model) model=$2 ;;
    --effort) effort=$2 ;;
    --out) out=$2 ;;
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

# The runner has no effort flag.
export CLAUDE_CODE_EFFORT_LEVEL=$effort
# --threshold 0 as score.py is the gate. 2 is the runner stopping early, at the cost ceiling.
ran=0
claude plugin eval "$plugin" --model "$model" --runs 3 --concurrency 3 \
  --ablation none --scaffold --trust-plugin --allow-tools $tools \
  --threshold 0 --max-cost-usd 8 --no-publish \
  --output-dir "$out" --report "$out/report.html" || ran=$?

scored=0
python3 -B "$here/score.py" "$out/aggregate-result.json" --out "$out" --effort "$effort" || scored=$?
echo "Results are in $out"
[ "$scored" = 0 ] || exit "$scored"
[ "$ran" != 2 ] || exit 2
