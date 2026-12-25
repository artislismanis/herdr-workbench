#!/usr/bin/env bash
# A refactor work item on dated-id's repo, whose plan says old and new agree and names no kind of test.
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
bash "$here/../fixture/build.sh"
cp "$here/work-item.md" "$here/tasks.md" run/
