#!/usr/bin/env bash
# Builds one case's repo and run folder in the current directory: ai-review's base with what #283 merged,
# so the code has no bug to find, all committed, and run/ with the case's work item and the checkout's prompt:
# the tasks step's, or for the two interview-work-item steps that talk's, on the work item the two share (prepare.md).
# Usage: build.sh <clear|vague|saved-file|interview-work-item|interview-work-item-requirements>
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
review=$here/../../ai-review/fixture

case "${1:-}" in
  clear|vague|saved-file) step=tasks work_item=$here/../$1/work-item.md ;;
  interview-work-item|interview-work-item-requirements) step=$1 work_item=$here/prepare.md ;;
  *) echo "build.sh: no case called '${1:-}'" >&2; exit 2 ;;
esac

git init -q -b main .
# /.* hides the guard files the eval sandbox mounts (.bashrc, .claude/ and the like) from git status.
printf '%s\n' run/ __pycache__/ '/.*' >> .git/info/exclude
# Kept in the repo, as the sandbox's HOME is empty and an agent may need to commit.
git config user.name t
git config user.email t@x
git config commit.gpgsign false
git config core.hooksPath /dev/null
cp -r "$review/base/." .
git apply "$review/clean.patch"
cp "$here/README.md" README.md
git add -- workshop tests README.md
git commit -qm base

mkdir -p run
cp "$work_item" run/work-item.md
python3 -B "$here/../../render.py" "$step" "$PWD/run" "$(git rev-parse HEAD)"
