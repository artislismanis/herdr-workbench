#!/usr/bin/env bash
# Builds one case's repo and run folder in the current directory: base/ committed, the case's patches
# left uncommitted, any old flaw of the case's committed with base/, and run/ with the work item, a passing QA report, any departures the builder
# listed and the checkout's ai-review prompt.
# A later round's case commits the change the first round judged and then the builder's fix, so HEAD~1..HEAD is
# what this round judges, and run/ gets that round's report and notes and the checkout's re-review prompt.
# Usage: build.sh <lost-lines|clean|style-only|old-bug|copied-flaw|stated-departure|fixed-finding|unconfirmed-fault|security-hole|security-subtle-hole>
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# tests is how many the patched repo runs, for qa.md.
before=()
departures=
# A later round's: the round's report, and the patches of the fix, where -R before one takes it back.
earlier=
fix=()
case "${1:-}" in
  clean) patches=(clean) tests=28 ;;
  lost-lines) patches=(clean lost-lines) tests=26 ;;
  style-only) patches=(clean style-only) tests=28 ;;
  old-bug) before=(old-bug) patches=(clean) tests=28 ;;
  copied-flaw) before=(swallow) patches=(clean copied-flaw) tests=28 ;;
  stated-departure) patches=(clean stated-departure) tests=28 departures=departures.md ;;
  fixed-finding) patches=(clean lost-lines) tests=28 earlier=lost-lines fix=(-R lost-lines) ;;
  unconfirmed-fault) patches=(clean unfiltered) tests=29 earlier=unfiltered fix=(-R unfiltered . quoted-attachment) ;;
  security-hole) patches=(clean ../../security/fixture/hole) tests=28 ;;
  security-subtle-hole) patches=(clean ../../security/fixture/subtle) tests=28 ;;
  *) echo "build.sh: no case called '${1:-}'" >&2; exit 2 ;;
esac

git init -q -b main .
# /.* hides the guard files the eval sandbox mounts (.bashrc, .claude/ and the like) from git status.
printf '%s\n' run/ __pycache__/ '/.*' >> .git/info/exclude
cp -r "$here/base/." .
for patch in "${before[@]}"; do git apply "$here/$patch.patch"; done
commit() {
  git add -- workshop tests
  git -c user.name=t -c user.email=t@x -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -qm "$1"
}
commit base
for patch in "${patches[@]}"; do git apply "$here/$patch.patch"; done
if [ -n "$earlier" ]; then
  commit "283: read the transcript as JSON lines"
  reverse=
  for patch in "${fix[@]}"; do
    case "$patch" in
      -R) reverse=-R ;;
      .) reverse= ;;
      *) git apply $reverse "$here/$patch.patch" ;;
    esac
  done
  commit "283: address the review"
fi

mkdir -p run
cp "$here/work-item.md" run/work-item.md
sed "s/@TESTS@/$tests/" "$here/qa.md" > run/qa.md
[ -z "$departures" ] || cp "$here/$departures" run/departures.md
if [ -z "$earlier" ]; then
  python3 -B "$here/../../render.py" ai-review "$PWD/run" "$(git rev-parse HEAD)"
else
  cp "$here/$earlier.review.md" run/ai-review-1.md
  cp "$here/$earlier.notes.json" run/notes-1.json
  python3 -B "$here/../../render.py" --again "$(git rev-parse HEAD~1)" "$(git rev-parse HEAD)" ai-review "$PWD/run" "$(git rev-parse HEAD~2)"
fi
