#!/usr/bin/env bats
# install.sh stops on a herdr, wt, hunk or gh below the minimum in pins, before it writes anything.

load helpers

setup() {
  stub_systemctl
  export HOME="$BATS_TEST_TMPDIR/home"
  mkdir -p "$HOME"
  stub_version herdr "herdr 0.9.5"
  stub_version wt "wt v0.85.1"
  stub_version hunk "0.26.0"
  stub_version gh "gh version 2.108.0 (2026-12-16)
https://github.com/cli/cli/releases/tag/v2.108.0"
}

install() { run --separate-stderr "$REPO_ROOT/install.sh" "$@"; }

@test "pins sources cleanly and holds a minimum for each tool" {
  run bash -c "set -e; . '$REPO_ROOT/pins'; echo \$HERDR_MIN \$WT_MIN \$HUNK_MIN \$GH_MIN"
  [ "$status" -eq 0 ]
  [ -z "$(bash -c ". '$REPO_ROOT/pins'" 2>&1)" ]
  [[ "$output" =~ ^[0-9.]+\ [0-9.]+\ [0-9.]+\ [0-9.]+$ ]]
}

@test "each tool's own version line reads as its version" {
  source "$REPO_ROOT/lib/common.sh"
  [ "$(tool_version "$BATS_TEST_TMPDIR/bin/herdr")" = 0.9.5 ]
  [ "$(tool_version "$BATS_TEST_TMPDIR/bin/wt")" = 0.85.1 ]
  [ "$(tool_version "$BATS_TEST_TMPDIR/bin/hunk")" = 0.26.0 ]
  [ "$(tool_version "$BATS_TEST_TMPDIR/bin/gh")" = 2.108.0 ]
}

@test "numbers compare part by part" {
  source "$REPO_ROOT/lib/common.sh"
  version_at_least 0.10.0 0.9.5
  version_at_least 2.108.0 2.48.0
  version_at_least 0.9.5 0.9.5
  ! version_at_least 0.9.4 0.9.5
  ! version_at_least 2.9.0 2.48.0
}

@test "tools at their minimum let the install go on" {
  rm "$BATS_TEST_TMPDIR/bin/herdr" "$BATS_TEST_TMPDIR/bin/hunk"
  install
  [ "$status" -eq 0 ]
  [ -f "$HOME/.config/worktrunk/config.toml" ]
}

@test "a tool below its minimum stops the install with HOME empty" {
  for row in "herdr|herdr 0.9.4|0.9.4" "wt|wt v0.85.0|0.85.0" "hunk|0.25.9|0.25.9" "gh|gh version 2.9.0 (2024-01-01)|2.9.0"; do
    IFS='|' read -r tool printed found <<<"$row"
    stub_version "$tool" "$printed"
    install
    [ "$status" -ne 0 ]
    grep -q "$tool $found" <<<"$stderr"
    grep -q "older than the minimum" <<<"$stderr"
    grep -q "https://github.com/.*/releases" <<<"$stderr"
    [ -z "$(ls -A "$HOME")" ]
    case "$tool" in herdr) stub_version herdr "herdr 0.9.5" ;; wt) stub_version wt "wt v0.85.1" ;; hunk) stub_version hunk "0.26.0" ;; gh) stub_version gh "gh version 2.108.0 (2026-12-16)" ;; esac
  done
}

@test "a version line it cannot read warns, names the line and does not stop the install" {
  rm "$BATS_TEST_TMPDIR/bin/herdr" "$BATS_TEST_TMPDIR/bin/hunk"
  stub_version wt "no numbers here"
  install
  [ "$status" -eq 0 ]
  grep -q 'no numbers here' <<<"$stderr"
  ! grep -q "too old" <<<"$stderr"
}

@test "an unreadable line next to an old tool counts only the old one" {
  rm "$BATS_TEST_TMPDIR/bin/herdr" "$BATS_TEST_TMPDIR/bin/hunk"
  stub_version wt "no numbers here"
  stub_version gh "gh version 2.9.0 (2024-01-01)"
  install
  [ "$status" -ne 0 ]
  grep -q "1 tool(s) too old" <<<"$stderr"
}

@test "the number after the tool's name wins over an earlier one" {
  source "$REPO_ROOT/lib/common.sh"
  stub_version herdr "built with rustc 1.80.0
herdr 0.9.5"
  [ "$(tool_version "$BATS_TEST_TMPDIR/bin/herdr")" = 0.9.5 ]
  stub_version wt "wt v0.85.1 (go1.22.3)"
  [ "$(tool_version "$BATS_TEST_TMPDIR/bin/wt")" = 0.85.1 ]
  stub_version hunk "node 20.1.0"
  [ "$(tool_version "$BATS_TEST_TMPDIR/bin/hunk")" = 20.1.0 ]
}

@test "a missing hunk warns on install and on --check" {
  rm "$BATS_TEST_TMPDIR/bin/herdr" "$BATS_TEST_TMPDIR/bin/hunk"
  install
  [ "$status" -eq 0 ]
  grep -q "hunk is not installed" <<<"$stderr"
  install --check
  [ "$status" -eq 0 ]
  grep -q "hunk is not installed" <<<"$stderr"
}

@test "a version on a later line or as x.y is read" {
  source "$REPO_ROOT/lib/common.sh"
  stub_version herdr "warning: something
herdr 0.9.5"
  [ "$(tool_version "$BATS_TEST_TMPDIR/bin/herdr")" = 0.9.5 ]
  stub_version herdr "herdr 1.0"
  [ "$(tool_version "$BATS_TEST_TMPDIR/bin/herdr")" = 1.0.0 ]
}

@test "a tool that hangs on --version is read as unreadable" {
  rm "$BATS_TEST_TMPDIR/bin/herdr" "$BATS_TEST_TMPDIR/bin/hunk"
  printf '#!/bin/sh\n[ "$1" = --version ] && sleep 30\nexit 0\n' >"$BATS_TEST_TMPDIR/bin/wt"
  run --separate-stderr timeout 20 "$REPO_ROOT/install.sh"
  [ "$status" -eq 0 ]
  grep -q "wt at .* printed no version" <<<"$stderr"
}

@test "--check and --dry-run stop on an old tool too" {
  stub_version hunk "0.25.9"
  install --check
  [ "$status" -ne 0 ]
  grep -q "hunk 0.25.9" <<<"$stderr"
  install --dry-run
  [ "$status" -ne 0 ]
}

@test "--check lists each tool with path, version and minimum" {
  install --check
  grep -q "herdr 0.9.5 at $BATS_TEST_TMPDIR/bin/herdr (minimum 0.9.5)" <<<"$output"
  grep -q "wt 0.85.1 at $BATS_TEST_TMPDIR/bin/wt (minimum 0.85.1)" <<<"$output"
  grep -q "hunk 0.26.0 at $BATS_TEST_TMPDIR/bin/hunk (minimum 0.26.0)" <<<"$output"
  grep -q "gh 2.108.0 at $BATS_TEST_TMPDIR/bin/gh (minimum 2.48.0)" <<<"$output"
}

@test "a missing tool is listed as missing and does not fail --check" {
  rm "$BATS_TEST_TMPDIR/bin/herdr" "$BATS_TEST_TMPDIR/bin/hunk"
  install
  install --check
  [ "$status" -eq 0 ]
  grep -q "herdr not installed (minimum 0.9.5)" <<<"$output"
  grep -q "hunk is not installed (minimum 0.26.0)" <<<"$stderr"
}

@test "--rollback and --help skip the check" {
  stub_version herdr "herdr 0.1.0"
  install --rollback
  [ "$status" -eq 0 ]
  install --help
  [ "$status" -eq 0 ]
}
