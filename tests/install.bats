#!/usr/bin/env bats
# install.sh against a throwaway HOME.

load helpers

setup() {
  stub_systemctl
  export HOME="$BATS_TEST_TMPDIR/home"
  mkdir -p "$HOME"
  stub_version gh "gh version 2.48.0 (2024-04-24)"
  CONFIG="$HOME/.config/worktrunk/config.toml"
}

install() { run --separate-stderr "$REPO_ROOT/install.sh" "$@"; }

tree_hash() {
  (cd "$HOME" && find . -type f -printf '%p %m\n' -exec sha256sum {} \; | sort | sha256sum)
}

toml() {
  python3 -c 'import sys, tomllib, json; print(json.dumps(tomllib.load(open(sys.argv[1], "rb"))))' "$CONFIG"
}

@test "fresh install writes executable hooks and the config block" {
  install
  [ "$status" -eq 0 ]
  [ -x "$HOME/.config/worktrunk/hooks/worktree-setup" ]
  [ -x "$HOME/.config/worktrunk/hooks/sync-default-branch" ]
  [ "$(head -1 "$CONFIG")" = "# >>> herdr-workshop:worktrunk >>>" ]
  cmp "$REPO_ROOT/claude/rules/workbench.md" "$HOME/.claude/rules/herdr-workshop/workbench.md"
  cmp "$REPO_ROOT/claude/skills/workshop-config/SKILL.md" "$HOME/.claude/skills/workshop-config/SKILL.md"
  cmp "$REPO_ROOT/claude/skills/use-workshop/SKILL.md" "$HOME/.claude/skills/use-workshop/SKILL.md"
}

@test "the installed rule caps a wait on a long job" {
  install
  rule="$HOME/.claude/rules/herdr-workshop/workbench.md"
  grep -q "CI or another long job, look again within 50 minutes" "$rule"
  grep -q "1-hour prompt cache stays warm" "$rule"
  grep -q "read the live state. A job with no progress is stuck" "$rule"
  grep -q "Never check every few seconds" "$rule"
}

@test "the Claude rule follows CLAUDE_CONFIG_DIR" {
  CLAUDE_CONFIG_DIR="$BATS_TEST_TMPDIR/claude" install
  [ "$status" -eq 0 ]
  [ -f "$BATS_TEST_TMPDIR/claude/rules/herdr-workshop/workbench.md" ]
  [ ! -e "$HOME/.claude" ]
}

@test "re-run is a no-op" {
  install
  before="$(tree_hash)"
  install
  [ "$status" -eq 0 ]
  [ "$(tree_hash)" = "$before" ]
  ! echo "$output" | grep -q wrote
}

@test "--dry-run on a fresh HOME writes nothing" {
  install --dry-run
  [ "$status" -eq 0 ]
  echo "$output" | grep -q "would write $CONFIG"
  [ -z "$(find "$HOME" -mindepth 1 -print -quit)" ]
}

@test "--check passes after install and fails on drift" {
  install
  install --check
  [ "$status" -eq 0 ]
  echo '# local edit' >>"$HOME/.config/worktrunk/hooks/worktree-setup"
  install --check
  [ "$status" -ne 0 ]
  echo "$stderr" | grep -q "worktree-setup differs"
}

@test "--check fails before anything is installed" {
  install --check
  [ "$status" -ne 0 ]
}

@test "settings below the block survive a refresh of the block" {
  install
  printf '\n[projects."github.com/acme/app"]\nworktree-path = "/tmp/elsewhere"\n' >>"$CONFIG"
  sed -i 's|^worktree-path = .*|worktree-path = "stale"|' "$CONFIG"
  install --check
  [ "$status" -ne 0 ]
  install
  [ "$status" -eq 0 ]
  grep -qF '[projects."github.com/acme/app"]' "$CONFIG"
  ! grep -q stale "$CONFIG"
  [ "$(grep -c '^# >>> herdr-workshop:worktrunk >>>$' "$CONFIG")" -eq 1 ]
}

@test "an install from before the rename gives way to the new one" {
  mkdir -p "$(dirname "$CONFIG")" "$HOME/.claude/rules/herdr-workbench"
  printf '# >>> herdr-workbench:worktrunk >>>\nold = 1\n# <<< herdr-workbench:worktrunk <<<\n[merge]\nsquash = false\n' >"$CONFIG"
  echo old >"$HOME/.claude/rules/herdr-workbench/workbench.md"
  install --check
  [ "$status" -ne 0 ]
  echo "$stderr" | grep -q "rules/herdr-workbench is left from before the rename"
  install
  [ "$status" -eq 0 ]
  ! grep -q herdr-workbench "$CONFIG"
  [ "$(grep -c '^# >>> herdr-workshop:worktrunk >>>$' "$CONFIG")" -eq 1 ]
  grep -qx 'squash = false' "$CONFIG"
  [ ! -e "$HOME/.claude/rules/herdr-workbench" ]
  install --check
  [ "$status" -eq 0 ]
}

@test "a dead link at the old rules folder goes too" {
  mkdir -p "$HOME/.claude/rules"
  ln -s "$HOME/gone" "$HOME/.claude/rules/herdr-workbench"
  install
  [ "$status" -eq 0 ]
  [ ! -L "$HOME/.claude/rules/herdr-workbench" ]
}

@test "the skill under its old name gives way to the new one" {
  install
  old="$HOME/.claude/skills/operate-workshop"
  new="$HOME/.claude/skills/use-workshop"
  mv "$new" "$old"
  install --dry-run
  [ "$status" -eq 0 ]
  echo "$output" | grep -qF "would remove $old"
  [ -f "$old/SKILL.md" ]
  install --check
  [ "$status" -ne 0 ]
  echo "$stderr" | grep -qF "$old is left from before the rename"
  install
  [ "$status" -eq 0 ]
  [ ! -e "$old" ]
  cmp "$REPO_ROOT/claude/skills/use-workshop/SKILL.md" "$new/SKILL.md"
  install --check
  [ "$status" -eq 0 ]
}

@test "the old skill goes from CLAUDE_CONFIG_DIR and from no other folder" {
  claude="$BATS_TEST_TMPDIR/my claude"
  mkdir -p "$claude/skills/operate-workshop" "$HOME/.claude/skills/operate-workshop"
  CLAUDE_CONFIG_DIR="$claude" install
  [ "$status" -eq 0 ]
  [ ! -e "$claude/skills/operate-workshop" ]
  [ -d "$HOME/.claude/skills/operate-workshop" ]
}

@test "a linked old skill loses the link and keeps what it points at" {
  mkdir -p "$HOME/dotfiles" "$HOME/.claude/skills"
  echo mine >"$HOME/dotfiles/SKILL.md"
  ln -s "$HOME/dotfiles" "$HOME/.claude/skills/operate-workshop"
  install
  [ "$status" -eq 0 ]
  [ ! -L "$HOME/.claude/skills/operate-workshop" ]
  [ "$(cat "$HOME/dotfiles/SKILL.md")" = mine ]
}

@test "once the old skill is gone a second install changes nothing, from any start" {
  RANDOM=1297
  for round in {1..40}; do
    export HOME="$BATS_TEST_TMPDIR/$round/home"
    claude="$HOME/.claude"
    unset CLAUDE_CONFIG_DIR
    case $((RANDOM % 3)) in
      1) export CLAUDE_CONFIG_DIR="$HOME/claude" claude="$HOME/claude" ;;
      2) export CLAUDE_CONFIG_DIR="$HOME/my claude" claude="$HOME/my claude" ;;
    esac
    old="$claude/skills/operate-workshop"
    new="$claude/skills/use-workshop"
    mine="$BATS_TEST_TMPDIR/$round/dotfiles"
    mkdir -p "$claude/skills" "$mine"
    echo mine >"$mine/SKILL.md"
    case $((RANDOM % 5)) in
      1) mkdir "$old" ;;
      2) mkdir -p "$old/notes"; echo old >"$old/SKILL.md"; echo mine >"$old/notes/a.md" ;;
      3) ln -s "$mine" "$old" ;;
      4) ln -s "$mine/gone" "$old" ;;
    esac
    case $((RANDOM % 3)) in
      1) mkdir "$new"; cp "$REPO_ROOT/claude/skills/use-workshop/SKILL.md" "$new" ;;
      2) mkdir "$new"; echo stale >"$new/SKILL.md" ;;
    esac
    install
    [ "$status" -eq 0 ]
    [ ! -e "$old" ]
    [ ! -L "$old" ]
    before="$(tree_hash)"
    install
    [ "$status" -eq 0 ]
    [ "$(tree_hash)" = "$before" ]
    [[ "$output$stderr" != *operate-workshop* ]]
    install --check
    [ "$status" -eq 0 ]
    cmp "$REPO_ROOT/claude/skills/use-workshop/SKILL.md" "$new/SKILL.md"
    [ "$(cat "$mine/SKILL.md")" = mine ]
  done
}

@test "a config with our begin marker but no end is left alone" {
  mkdir -p "$(dirname "$CONFIG")"
  printf '# >>> herdr-workshop:worktrunk >>>\nold = 1\n[merge]\nsquash = false\n' >"$CONFIG"
  before="$(cat "$CONFIG")"
  install
  [ "$status" -ne 0 ]
  echo "$stderr" | grep -q "end marker"
  [ "$(cat "$CONFIG")" = "$before" ]
}

@test "a symlinked config is written through the link and keeps its mode" {
  mkdir -p "$(dirname "$CONFIG")" "$HOME/dotfiles"
  printf '[merge]\nsquash = false\n' >"$HOME/dotfiles/worktrunk.toml"
  chmod 640 "$HOME/dotfiles/worktrunk.toml"
  ln -s "$HOME/dotfiles/worktrunk.toml" "$CONFIG"
  install
  [ "$status" -eq 0 ]
  [ -L "$CONFIG" ]
  [ "$(head -1 "$HOME/dotfiles/worktrunk.toml")" = "# >>> herdr-workshop:worktrunk >>>" ]
  [ "$(stat -c %a "$HOME/dotfiles/worktrunk.toml")" = 640 ]
  install --check
  [ "$status" -eq 0 ]
}

@test "an existing config without the block gets it on top" {
  mkdir -p "$(dirname "$CONFIG")"
  printf '[merge]\nsquash = false\n' >"$CONFIG"
  install
  [ "$(head -1 "$CONFIG")" = "# >>> herdr-workshop:worktrunk >>>" ]
  json="$(toml)"
  echo "$json" | python3 -c 'import sys, json; c = json.load(sys.stdin); assert c["merge"] == {"squash": False}, c'
}

@test "the block is valid TOML and our keys stay top-level under a user table" {
  install
  printf '\n[projects."github.com/acme/app"]\nmerge.squash = false\n' >>"$CONFIG"
  toml | python3 -c '
import sys, json
c = json.load(sys.stdin)
assert c["worktree-path"] == "~/.herdr/worktrees/{{ repo }}/{{ branch | sanitize }}", c
assert "sync-default-branch" in c["pre-switch"]
assert "worktree-setup" in c["pre-start"]
assert "rm" in c["aliases"]
assert c["step"]["copy-ignored"]["exclude"] == [".venv/", "node_modules/"]
assert set(c["projects"]["github.com/acme/app"]) == {"merge"}, c
'
}

@test "--rollback prints a recipe and changes nothing" {
  install --rollback
  [ "$status" -eq 0 ]
  echo "$output" | grep -q "rm -f \"$HOME/.config/worktrunk/hooks/worktree-setup\""
  [ -z "$(find "$HOME" -mindepth 1 -print -quit)" ]
}

@test "the rollback recipe removes the block and keeps the rest" {
  install
  printf '\n[merge]\nsquash = false\n' >>"$CONFIG"
  "$REPO_ROOT/install.sh" --rollback | bash
  [ ! -e "$HOME/.config/worktrunk/hooks" ]
  [ ! -e "$HOME/.claude/skills/workshop-config" ]
  [ ! -e "$HOME/.claude/skills/use-workshop" ]
  ! grep -q herdr-workshop "$CONFIG"
  grep -qx 'squash = false' "$CONFIG"
}

@test "the annotate pane gets S to send, below settings of yours" {
  cfg="$HOME/.config/plannotator-tui/config.toml"
  mkdir -p "$(dirname "$cfg")"
  printf '[ui]\ncopy_on_select = false\n' >"$cfg"
  install
  [ "$status" -eq 0 ]
  python3 -c '
import sys, tomllib
c = tomllib.load(open(sys.argv[1], "rb"))
assert c["ui"] == {"copy_on_select": False}, c
assert c["keys"] == {"send": ["E", "S"], "send-and-close": ["Z"]}, c
' "$cfg"
}

@test "a keys table of yours in the annotate config stops the install" {
  cfg="$HOME/.config/plannotator-tui/config.toml"
  mkdir -p "$(dirname "$cfg")"
  printf '[keys]\nreload = ["R"]\n' >"$cfg"
  install
  [ "$status" -ne 0 ]
  grep -qx 'reload = \["R"\]' "$cfg"
  ! grep -q herdr-workshop "$cfg"
}
