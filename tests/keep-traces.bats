#!/usr/bin/env bats
load helpers

setup() {
  export TMPDIR=$BATS_TEST_TMPDIR/tmp ANTHROPIC_API_KEY='' CLAUDE_CODE_OAUTH_TOKEN=sekret-token
  mkdir -p "$TMPDIR"/claude-eval-{ok,leak,empty}/out
  echo '{"type":"result"}' >"$TMPDIR/claude-eval-ok/out/trace.jsonl"
  echo '{"env":"sekret-token"}' >"$TMPDIR/claude-eval-leak/out/trace.jsonl"
  chmod 000 "$TMPDIR/claude-eval-ok" # as the runner leaves what it keeps
  OUT=$BATS_TEST_TMPDIR/upload
  mkdir -p "$OUT/skill"
  echo '{"evidence":"sekret-token"}' >"$OUT/skill/aggregate-result.json"
  echo 'sekret-token' >"$BATS_TEST_TMPDIR/report.html"
}

teardown() { chmod -R u+rwX "$TMPDIR"; }

@test "keeps each run's whole trace, and nothing that holds a credential" {
  KEEP_TRACES=1 run "$REPO_ROOT/.github/keep-traces.sh" "$OUT" "$BATS_TEST_TMPDIR/report.html"
  [ "$status" -eq 0 ]
  [ "$(cd "$OUT" && find . -type f)" = ./traces/claude-eval-ok.jsonl ]
  [ ! -e "$BATS_TEST_TMPDIR/report.html" ]
  [[ "$output" == *"claude-eval-leak.jsonl holds a credential"* ]]
}

@test "keeps no trace unless asked, and still deletes what holds a credential" {
  run "$REPO_ROOT/.github/keep-traces.sh" "$OUT" "$BATS_TEST_TMPDIR/report.html"
  [ "$status" -eq 0 ]
  [ -z "$(cd "$OUT" && find . -type f)" ]
  [ ! -e "$BATS_TEST_TMPDIR/report.html" ]
}

@test "a part that fails on purpose" { false; }
