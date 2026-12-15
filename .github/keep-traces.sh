#!/usr/bin/env bash
# Copies the trace of each run that `claude plugin eval --keep-temp` left under TMPDIR into a folder,
# named for its run directory as tracePath in aggregate-result.json is. A trace holding a credential
# is left out, as the folder goes into a public artifact. Usage: keep-traces.sh <folder>
set -euo pipefail
out=$1
mkdir -p "$out"
for run in "${TMPDIR:-/tmp}"/claude-eval-*; do
  [ -d "$run" ] || continue
  chmod -R u+rwX "$run" # the runner seals what it keeps, mode 000
  trace=$run/out/trace.jsonl
  [ -f "$trace" ] || continue
  for secret in "${ANTHROPIC_API_KEY:-}" "${CLAUDE_CODE_OAUTH_TOKEN:-}"; do
    if [ -n "$secret" ] && grep -qF -- "$secret" "$trace"; then
      echo "::warning::${run##*/}: its trace holds a credential, so it isn't kept"
      continue 2
    fi
  done
  cp "$trace" "$out/${run##*/}.jsonl"
done
