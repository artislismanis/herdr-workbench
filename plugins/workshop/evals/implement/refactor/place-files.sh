#!/usr/bin/env bash
# A refactor ticket on dated-id's repo, whose plan says old and new agree and names no kind of test.
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
bash "$here/../fixture/build.sh"
cp "$here/brief.md" "$here/tasks.md" run/
