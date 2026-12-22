#!/usr/bin/env bash
# ci-part.sh <bats|workshop> <part> <parts>: print the test files of one part, counted from 0.
# ci-part.sh <bats|workshop> check <parts>: fail unless the parts hold each tracked test file once.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

suite="$1" part="$2" parts="$3"
case "$suite" in
  bats) dir=tests names=('*.bats') ;;
  workshop) dir=plugins/workshop/tests names=('test_*.py' '*_test.py') ;;
  *) echo "ci-part: no suite $suite" >&2; exit 1 ;;
esac

# A file weighs its size in KB. One far slower or faster than its size has its own weight here.
weights="
plugins/workshop/tests/test_evals.py 600
plugins/workshop/tests/test_suite_line_wake.py 80
plugins/workshop/tests/test_tool_minimums.py 150
tests/herdr.bats 24
tests/hunk-github.bats 4
tests/tool-versions.bats 13
tests/win-bridge.bats 19
"

# The heaviest file goes first, each to the lightest part.
split() {
  local name
  for name in "${names[@]}"; do find "$dir" -type f -name "$name" -printf '%s %p\n'; done |
    awk -v weights="$weights" '
      BEGIN { n = split(weights, w); for (i = 1; i < n; i += 2) own[w[i]] = w[i + 1] }
      { print ($2 in own ? own[$2] : $1 / 1000), $2 }' |
    LC_ALL=C sort -u | LC_ALL=C sort -k1,1gr -k2,2 |
    awk -v part="$1" -v parts="$parts" '
      {
        to = 0
        for (i = 1; i < parts; i++) if (load[i] + 0 < load[to] + 0) to = i
        load[to] += $1
        if (to == part) { print $2; found = 1 }
      }
      END { if (!found) { print "ci-part: part " part " of " parts " is empty" > "/dev/stderr"; exit 1 } }'
}

if [ "$part" != check ]; then
  split "$part"
  exit
fi

held="$(for ((i = 0; i < parts; i++)); do split "$i"; done | LC_ALL=C sort)"
tracked="$(for name in "${names[@]}"; do git ls-files ":(glob)$dir/**/$name"; done | LC_ALL=C sort -u)"
[ -n "$tracked" ] || { echo "ci-part: git has no $suite test files" >&2; exit 1; }
if ! diff <(echo "$tracked") <(echo "$held"); then
  echo "ci-part: the $parts $suite parts don't hold each tracked test file once" >&2
  exit 1
fi
echo "$parts $suite parts hold each of $(wc -l <<<"$tracked") test files once"
