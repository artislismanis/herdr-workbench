#!/usr/bin/env bash
# dated-id's repo and run folder, with the plan as it was before #494: a Non-goal and no release steps.
set -eu
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
bash "$here/../fixture/build.sh"
cp "$here/tasks.md" run/
