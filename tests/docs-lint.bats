#!/usr/bin/env bats
# The docs check (lib/docs_tool.py, run by lint.sh) on a throwaway docs/ folder.
# helpers.bash drops every PATH folder under the real HOME, which hides a uv put
# there, so the PATH is kept before it loads and uv is looked up in that. Bats
# reads this file once to list the tests, and what that read exports reaches the
# run, so the first value is the one kept.
: "${DOCS_LINT_REAL_PATH=$PATH}" "${DOCS_LINT_REAL_HOME=$HOME}"
export DOCS_LINT_REAL_PATH DOCS_LINT_REAL_HOME
REAL_PATH=$DOCS_LINT_REAL_PATH
REAL_HOME=$DOCS_LINT_REAL_HOME
load helpers

setup() {
  UV=$(PATH=$REAL_PATH command -v uv || true)
  [ -n "$UV" ] || skip "uv is not installed, so the docs check can't run"
  # A fresh HOME per test would download pyyaml and Python each time.
  export UV_CACHE_DIR=${UV_CACHE_DIR:-$REAL_HOME/.cache/uv}
  export UV_PYTHON_INSTALL_DIR=${UV_PYTHON_INSTALL_DIR:-$REAL_HOME/.local/share/uv/python}
  # A mise shim finds its tool through HOME, so uv runs under the real one.
  mkdir -p "$BATS_TEST_TMPDIR/uvbin"
  printf '#!/bin/sh\nHOME=%q exec %q "$@"\n' "$REAL_HOME" "$UV" >"$BATS_TEST_TMPDIR/uvbin/uv"
  chmod +x "$BATS_TEST_TMPDIR/uvbin/uv"
  export PATH="$BATS_TEST_TMPDIR/uvbin:$PATH"
  REPO=$BATS_TEST_TMPDIR/repo
  mkdir -p "$REPO/lib" "$REPO/docs/reference"
  cp "$REPO_ROOT/lint.sh" "$REPO/lint.sh"
  cp "$REPO_ROOT/lib/docs_tool.py" "$REPO/lib/docs_tool.py"
  printf -- '---\nokf_version: "0.3"\ntitle: "T"\ndescription: "A throwaway bundle."\nlicense: MIT\n---\n' >"$REPO/docs/index.md"
  page good Reference
  printf '# Reference\n\n* [Good](good.md) - A page.\n' >"$REPO/docs/reference/index.md"
}

# page NAME [TYPE]: a page in reference/, with no type line when TYPE is empty.
page() {
  {
    printf -- '---\n'
    [ -z "${2-}" ] || printf 'type: %s\n' "$2"
    printf 'title: "%s"\ndescription: "A page."\nstatus: draft\ntags: [x]\n---\nBody.\n' "$1"
  } >"$REPO/docs/reference/$1.md"
}

check() { (cd "$REPO" && uv run --script lib/docs_tool.py lint --root docs); }

@test "a valid page passes" {
  run check
  [ "$status" -eq 0 ]
}

@test "a page with no type fails, naming the page and the fault" {
  page bare ""
  printf '* [Bare](bare.md) - A page.\n' >>"$REPO/docs/reference/index.md"
  run check
  [ "$status" -ne 0 ]
  [[ "$output" == *"docs/reference/bare.md: missing \`type\`"* ]]
}

@test "a page with an unknown type fails, naming the page and the fault" {
  page odd Bogus
  printf '* [Odd](odd.md) - A page.\n' >>"$REPO/docs/reference/index.md"
  run check
  [ "$status" -ne 0 ]
  [[ "$output" == *"docs/reference/odd.md: unknown type \`Bogus\`"* ]]
}

@test "a page missing from its folder's index fails, naming the page and the fault" {
  page lost Reference
  run check
  [ "$status" -ne 0 ]
  [[ "$output" == *"docs/reference/lost.md: missing from docs/reference/index.md"* ]]
}

# lint.sh needs git, for the files it checks, and a repo that has them tracked.
tracked() {
  (cd "$REPO" && git init -q && git add -A && git commit -qm x)
}

@test "a full lint.sh runs the docs check, and fails when it does" {
  tracked
  run bash "$REPO/lint.sh"
  [ "$status" -eq 0 ]
  [[ "$output" == *"lint: ok"* ]]
  page lost Reference
  run bash "$REPO/lint.sh"
  [ "$status" -ne 0 ]
  [[ "$output" == *"docs/reference/lost.md: missing from docs/reference/index.md"* ]]
  [[ "$output" != *"lint: ok"* ]]
}

@test "lint.sh with files checks only those scripts, not the docs" {
  page lost Reference
  tracked
  printf '#!/usr/bin/env bash\necho hi\n' >"$REPO/ok.sh"
  run bash "$REPO/lint.sh" ok.sh
  [ "$status" -eq 0 ]
  [[ "$output" == "lint: ok" ]]
}

@test "a full lint.sh with no uv fails naming uv, and never says ok" {
  tracked
  # Only what lint.sh calls, so there is no uv: shellcheck and the coreutils it uses.
  bin=$BATS_TEST_TMPDIR/bin
  mkdir -p "$bin"
  for tool in bash git head dirname shellcheck; do
    ln -s "$(PATH=$REAL_PATH command -v "$tool")" "$bin/$tool"
  done
  PATH=$bin run bash "$REPO/lint.sh"
  [ "$status" -ne 0 ]
  [[ "$output" == *"uv not found"* ]]
  [[ "$output" != *"lint: ok"* ]]
}
