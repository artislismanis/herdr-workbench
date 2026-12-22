#!/usr/bin/env bash
# bash -n and shellcheck over every tracked shell script (by .sh, .bash or
# shebang), then the docs check over docs/ on a full run. Usage: ./lint.sh [file ...]
# With file arguments only those scripts are checked, as a hook wants.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
# A full run waits its turn in the machine's line for full suites, where the wrapper is here.
if [ "$#" -eq 0 ] && [ -z "${LINT_IN_LINE:-}" ] && [ -x plugins/workshop/bin/workshop ]; then
  LINT_IN_LINE=1 exec plugins/workshop/bin/workshop suite -- bash lint.sh
fi

if [ "$#" -gt 0 ]; then
  files=("$@")
else
  mapfile -t files < <(git ls-files)
fi

targets=()
for f in "${files[@]}"; do
  [ -f "$f" ] || continue
  case "$f" in
    *.sh|*.bash) targets+=("$f"); continue ;;
    *.*) continue ;;
  esac
  case "$(head -1 "$f")" in '#!/usr/bin/env bash'*|'#!/bin/bash'*|'#!/bin/sh'*) targets+=("$f") ;; esac
done

fail=0
for f in "${targets[@]}"; do
  bash -n "$f" || fail=1
  shellcheck -S warning -x "$f" || fail=1
done
if [ "$#" -eq 0 ]; then
  if command -v uv >/dev/null 2>&1; then
    uv run --script lib/docs_tool.py lint --root docs || fail=1
  else
    echo "lint: uv not found, and the docs check needs it: https://docs.astral.sh/uv/" >&2
    fail=1
  fi
fi
[ "$fail" = 0 ] && echo "lint: ok"
exit "$fail"
