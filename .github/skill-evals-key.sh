#!/usr/bin/env bash
# What a skill's trials in skill-evals.yml depend on.
# Usage: skill-evals-key.sh key <skill> <claude-code-version>   the cache key of a pass
#        skill-evals-key.sh touched <skill>                     whether HEAD, a PR's merge commit, changes it
set -euo pipefail
command="${1:-}" skill="${2:-}"
paths=("claude/skills/$skill" .github/workflows/skill-evals.yml)
case "$skill" in
  workshop-config) paths+=(plugins/workshop/config.example.toml) ;;
  operate-workshop) ;;
  *) echo "skill-evals-key: unknown skill: $skill" >&2; exit 2 ;;
esac

case "$command" in
  key)
    files="$(git ls-files -s -- "${paths[@]}")"
    hash="$(printf '%s\n%s\n' "${3:?no Claude Code version}" "$files" | sha256sum)"
    echo "skill-evals-$skill-${hash%% *}"
    ;;
  touched)
    changed="$(git diff --name-only --no-renames HEAD^1 HEAD -- "${paths[@]}")"
    if [ -n "$changed" ]; then echo true; else echo false; fi
    ;;
  *) echo "skill-evals-key: unknown command: $command" >&2; exit 2 ;;
esac
