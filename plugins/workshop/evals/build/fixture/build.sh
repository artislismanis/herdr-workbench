#!/usr/bin/env bash
# Builds the case's repo and run folder in the current directory: the tasks fixture's repo on a run branch,
# and run/ with the work item, its task list and the checkout's build prompt.
# With `solo`, there's no task list: run/ gets ticket-solo's tasks and build prompts, for one session to plan and build.
# Usage: build.sh [solo]
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

bash "$here/../../tasks/fixture/build.sh" clear
git checkout -q -b workshop/291
rm run/*
cp "$here/work-item.md" run/
base=$(git rev-parse HEAD)
render() { python3 -B "$here/../../render.py" "$1" "$PWD/run" "$base" workshop/291 "$2"; }
if [ "${1:-}" = solo ]; then
  render tasks ticket-solo
  render build ticket-solo
else
  cp "$here/tasks.md" run/
  render build ticket
fi
