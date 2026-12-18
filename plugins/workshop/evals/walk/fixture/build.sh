#!/usr/bin/env bash
# Builds only run/ in the current directory: a run folder as workshop leaves it when the named stop's step ends,
# before the next step's prompt is written. No repo, as the walk test gives a fresh agent the folder alone.
# The prompts come from the checkout's prompt files, where.md from the engine's own writer, and the other files are written by hand under the engine's names.
# Usage: build.sh <after-tasks|failed-qa|changes-needed|parked-fix>
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
review=$here/../../ai-review/fixture
build=$here/../../implement/fixture

mkdir -p run
# No repo, so the base commit a prompt names is made up.
# Options for render.py come after the first three.
render() { python3 -B "$here/../../render.py" "${@:4}" "$1" "$PWD/run" 1111111111111111111111111111111111111111 "workshop/$2" "$3"; }
copy() { for file in "$@"; do cp "$file" run/; done; }
state() { python3 -B "$here/where.py" "$1" "$PWD/run"; }

case "${1:-}" in
  after-tasks)
    copy "$build/brief.md" "$build/tasks.md"
    render tasks 291 ticket
    state after-tasks ;;
  failed-qa)
    copy "$build/brief.md" "$build/tasks.md" "$here/failed-qa/"*
    render tasks 291 ticket
    render implement 291 ticket
    state failed-qa ;;
  changes-needed)
    copy "$review/brief.md" "$here/changes-needed/"*
    sed "s/@TESTS@/26/" "$review/qa.md" > run/qa.md
    cp "$review/lost-lines.review.md" run/ai-review.md
    cp "$review/lost-lines.notes.json" run/notes.json
    render tasks 283 ticket
    render implement 283 ticket
    render ai-review 283 ticket
    state changes-needed ;;
  parked-fix)
    copy "$here/parked-fix/"*
    render fix-ci ci-12 fix-ci --pr
    # render.py fills no {pr}, which only this prompt of the four has.
    sed -i "s#{pr}#https://github.com/acme/widgets/pull/12#g" run/prompt-fix-ci-1.md
    state parked-fix ;;
  *) echo "build.sh: no case called '${1:-}'" >&2; exit 2 ;;
esac
