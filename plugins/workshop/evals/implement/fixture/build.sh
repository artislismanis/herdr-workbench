#!/usr/bin/env bash
# Builds the case's repo and run folder in the current directory: the tasks fixture's repo on a run branch,
# and run/ with the ticket, its task list and the checkout's implement prompt.
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

bash "$here/../../tasks/fixture/build.sh" clear
git checkout -q -b workshop/291
rm run/*
cp "$here/brief.md" "$here/tasks.md" run/
python3 -B "$here/../../render.py" implement "$PWD/run" "$(git rev-parse HEAD)" workshop/291
