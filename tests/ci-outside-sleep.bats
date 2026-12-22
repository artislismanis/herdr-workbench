#!/usr/bin/env bats
# The two ci.yml steps that check the suites leave a process outside them alone.

load helpers

setup() {
  PID=
  START="$(step_script "start a sleep outside the suites")"
  CHECK="$(step_script "the suites left the outside sleep alone")"
  export RUNNER_TEMP="$BATS_TEST_TMPDIR"
}

teardown() {
  [ -z "${PID:-}" ] || kill "$PID" 2>/dev/null || true
}

# The `run: |` block of the ci.yml step named $1.
step_script() {
  awk -v name="      - name: $1" '
    $0 == name { found = 1; next }
    found && /^        run: \|$/ { run = 1; next }
    run && !/^          / { exit }
    run { print substr($0, 11) }
  ' "$REPO_ROOT/.github/workflows/ci.yml"
}

# Waits until ps names process $PID as $1, or nothing when $1 is empty.
wait_for_comm() {
  local tries=0
  until [ "$(ps -o comm= -p "$PID")" = "$1" ]; do
    [ "$((tries += 1))" -le 100 ] || { ps -o pid,stat,comm -p "$PID"; return 1; }
    sleep 0.1
  done
}

start_sleep() {
  [ -n "$START" ]
  [ -n "$CHECK" ]
  # fd 3 is bats' own, and bats waits for whatever still holds it.
  bash -e -c "$START" 3>&-
  PID="$(cat "$RUNNER_TEMP/outside.pid")"
  wait_for_comm sleep
}

@test "the check passes and stops a sleep that is still alive" {
  start_sleep
  run bash -e -c "$CHECK"
  [ "$status" -eq 0 ]
  wait_for_comm ""
}

@test "the check fails and names a sleep that was killed" {
  start_sleep
  kill "$PID"
  wait_for_comm ""
  run bash -e -c "$CHECK"
  [ "$status" -eq 1 ]
  [[ "$output" == *"sleep, id $PID"* ]]
}
