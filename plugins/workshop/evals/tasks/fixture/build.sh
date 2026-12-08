#!/usr/bin/env bash
# Builds one case's repo and run folder in the current directory: ai-review's base with what #283 merged,
# so the code has no bug to find, all committed, and run/ with the case's ticket and the checkout's tasks prompt.
# Usage: build.sh <clear|vague>
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
review=$here/../../ai-review/fixture

case "${1:-}" in
  clear|vague) ;;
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
cp "$here/../$1/brief.md" run/brief.md
python3 -B "$here/../../render.py" tasks "$PWD/run" "$(git rev-parse HEAD)"
