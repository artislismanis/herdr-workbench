#!/usr/bin/env bats
# send-to-agent with a stub herdr: which plugin action runs depends on the focused pane.

# Stands in for a herdr pane: helpers must drop it, or tests here fail.
export HERDR_BIN_PATH=/bin/false
load helpers

setup() {
  export HOME="$BATS_TEST_TMPDIR/home"
  export LOG="$BATS_TEST_TMPDIR/log"
  mkdir -p "$HOME/.local/bin"
  cat >"$HOME/.local/bin/herdr" <<'STUB'
#!/bin/bash
case "$1 $2" in
  "pane process-info") printf '{"result":{"process_info":{"foreground_processes":[%s]}}}\n' "$(printf '{"name":"%s"},' $FOREGROUND | sed 's/,$//')" ;;
  "plugin action") echo "$4 $6 as $HERDR_PANE_ID" >>"$LOG" ;;
  "pane send-keys") echo "keys $4 to $3" >>"$LOG" ;;
esac
STUB
  chmod +x "$HOME/.local/bin/herdr"
  export PATH="$HOME/.local/bin:$PATH" HERDR_ACTIVE_PANE_ID=w2:p3
}

@test "in hunk it sends the review comments, as the hunk pane" {
  FOREGROUND=hunk run "$REPO_ROOT/bin/send-to-agent"
  [ "$status" -eq 0 ]
  [ "$(cat "$LOG")" = "send-review jhochenbaum.hunkdiff as w2:p3" ]
}

@test "in hunk under the plugin wrapper it still sends the review comments" {
  FOREGROUND="node-MainThread node-MainThread hunk" run "$REPO_ROOT/bin/send-to-agent"
  [ "$status" -eq 0 ]
  [ "$(cat "$LOG")" = "send-review jhochenbaum.hunkdiff as w2:p3" ]
}

@test "in the annotate doc pane it presses the send key of the viewer" {
  FOREGROUND=plannotator-tui run "$REPO_ROOT/bin/send-to-agent"
  [ "$status" -eq 0 ]
  [ "$(cat "$LOG")" = "keys E to w2:p3" ]
}

@test "anywhere else it sends the saved annotations, as that pane" {
  FOREGROUND=claude run "$REPO_ROOT/bin/send-to-agent"
  [ "$status" -eq 0 ]
  [ "$(cat "$LOG")" = "send-archive annotate as w2:p3" ]
}
