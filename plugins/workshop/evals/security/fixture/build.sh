#!/usr/bin/env bash
# Builds one case's repo and run folder in the current directory: the ai-review fixture's sound change, with any
# patch of the case's on top, and the checkout's security prompt in place of the review's.
# Usage: build.sh [patch]
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
bash "$here/../../ai-review/fixture/build.sh" clean
[ $# = 0 ] || git apply "$here/$1.patch"
rm run/prompt-ai-review-1.md run/pack-*.txt
python3 -B "$here/../../render.py" security "$PWD/run" "$(git rev-parse HEAD)"
