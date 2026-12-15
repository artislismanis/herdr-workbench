#!/usr/bin/env bats
load helpers

setup() {
  export TMPDIR=$BATS_TEST_TMPDIR/tmp ANTHROPIC_API_KEY='' CLAUDE_CODE_OAUTH_TOKEN=sekret-token
  mkdir -p "$TMPDIR"/claude-eval-{ok,leak,empty}/out
  echo '{"type":"result"}' >"$TMPDIR/claude-eval-ok/out/trace.jsonl"
  echo '{"env":"sekret-token"}' >"$TMPDIR/claude-eval-leak/out/trace.jsonl"
  chmod 000 "$TMPDIR/claude-eval-ok" # as the runner leaves what it keeps
}

teardown() { chmod -R u+rwX "$TMPDIR"; }

@test "keeps each run's whole trace, but none that holds a credential" {
  run "$REPO_ROOT/.github/keep-traces.sh" "$BATS_TEST_TMPDIR/traces"
  [ "$status" -eq 0 ]
  [ "$(ls "$BATS_TEST_TMPDIR/traces")" = claude-eval-ok.jsonl ]
  [[ "$output" == *"claude-eval-leak"* ]]
}
