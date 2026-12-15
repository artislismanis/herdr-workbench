#!/usr/bin/env bash
# Readies what a skill-evals run uploads, which anyone can download from a public repo. With
# KEEP_TRACES set, copies the trace of each run that `claude plugin eval --keep-temp` left under
# TMPDIR into <folder>/traces, named for its run directory as tracePath in aggregate-result.json
# is. Then, always, deletes every file in the folder, or among the other files named, that holds
# a credential.
# Usage: [KEEP_TRACES=1] keep-traces.sh <folder> [file...]
set -euo pipefail
if [ -n "${KEEP_TRACES:-}" ]; then
  mkdir -p "$1/traces"
  for run in "${TMPDIR:-/tmp}"/claude-eval-*; do
    [ -d "$run" ] || continue
    chmod -R u+rwX "$run" # the runner seals what it keeps, mode 000
    [ ! -f "$run/out/trace.jsonl" ] || cp "$run/out/trace.jsonl" "$1/traces/${run##*/}.jsonl"
  done
fi
for secret in "${ANTHROPIC_API_KEY:-}" "${CLAUDE_CODE_OAUTH_TOKEN:-}"; do
  [ -n "$secret" ] || continue
  for path in "$@"; do
    [ -e "$path" ] || continue
    # grep answers 1 for nothing found. Anything else stops here, so nothing unchecked is uploaded.
    found=$(grep -rlF -- "$secret" "$path") || { [ $? = 1 ]; continue; }
    while IFS= read -r file; do
      rm -- "$file"
      echo "::warning::${file##*/} holds a credential, so it isn't uploaded"
    done <<<"$found"
  done
done
