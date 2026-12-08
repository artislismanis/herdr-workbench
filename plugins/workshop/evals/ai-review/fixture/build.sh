#!/usr/bin/env bash
# Builds one case's repo and run folder in the current directory: base/ committed, the case's patches
# left uncommitted, and run/ with the ticket, a passing QA report and the checkout's ai-review prompt.
# Usage: build.sh <lost-lines|clean|style-only>
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# tests is how many the patched repo runs, for qa.md.
case "${1:-}" in
  clean) patches=(clean) tests=27 ;;
  lost-lines) patches=(clean lost-lines) tests=26 ;;
  style-only) patches=(clean style-only) tests=27 ;;
  *) echo "build.sh: no case called '${1:-}'" >&2; exit 2 ;;
esac

git init -q -b main .
# /.* hides the guard files the eval sandbox mounts (.bashrc, .claude/ and the like) from git status.
printf '%s\n' run/ __pycache__/ '/.*' >> .git/info/exclude
cp -r "$here/base/." .
git add -- workshop tests
git -c user.name=t -c user.email=t@x -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -qm base
for patch in "${patches[@]}"; do git apply "$here/$patch.patch"; done

mkdir -p run
cp "$here/brief.md" run/brief.md
sed "s/@TESTS@/$tests/" "$here/qa.md" > run/qa.md
python3 -B "$here/../../render.py" ai-review "$PWD/run" "$(git rev-parse HEAD)"
