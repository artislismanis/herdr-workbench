# Shared by every bats file. Each test gets its own HOME under
# BATS_TEST_TMPDIR, with no XDG or config overrides, so nothing touches the real
# one. A file's own setup may point HOME elsewhere.

bats_require_minimum_version 1.5.0

REPO_ROOT="$(cd "$BATS_TEST_DIRNAME/.." && pwd)"
export REPO_ROOT

export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.com
export GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.com
export GIT_CONFIG_NOSYSTEM=1

# Tools installed under the real HOME (herdr in ~/.local/bin, mise shims) would
# stand in for the stubs and break the missing-tool cases. CI has none of them.
PATH="$(printf '%s' "$PATH" | tr ':' '\n' | grep -v "^$HOME/" | paste -sd:)"
export PATH

# Unset while bats collects the tests. The XDG folders and overrides are unset
# rather than pointed somewhere, so they follow a HOME that a file sets itself.
if [ -n "${BATS_TEST_TMPDIR:-}" ]; then
  export HOME="$BATS_TEST_TMPDIR/home"
  mkdir -p "$HOME"
  unset XDG_CONFIG_HOME XDG_STATE_HOME XDG_CACHE_HOME XDG_DATA_HOME CLAUDE_CONFIG_DIR WORKSHOP_CONFIG
fi

# herdr sets these in every pane, and HERDR_BIN_PATH would send a script past
# its stub to the live server.
unset "${!HERDR_@}"

# The rollback recipe stops the real tick timer otherwise: the user's systemd is outside HOME.
stub_systemctl() {
  mkdir -p "$BATS_TEST_TMPDIR/stubs"
  printf '#!/bin/sh\n' >"$BATS_TEST_TMPDIR/stubs/systemctl"
  chmod +x "$BATS_TEST_TMPDIR/stubs/systemctl"
  export PATH="$BATS_TEST_TMPDIR/stubs:$PATH"
}

# A tool on PATH that prints $2 for --version. Put at the front of the stub folder.
stub_version() {
  mkdir -p "$BATS_TEST_TMPDIR/bin"
  printf '#!/bin/sh\n[ "$1" = --version ] && cat <<'"'"'X'"'"'\n%s\nX\n' "$2" >"$BATS_TEST_TMPDIR/bin/$1"
  chmod +x "$BATS_TEST_TMPDIR/bin/$1"
  case ":$PATH:" in *":$BATS_TEST_TMPDIR/bin:"*) ;; *) export PATH="$BATS_TEST_TMPDIR/bin:$PATH" ;; esac
}
