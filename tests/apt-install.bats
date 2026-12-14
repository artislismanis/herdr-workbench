#!/usr/bin/env bats
# .github/apt-install.sh, and the workflows' apt lines, against the real apt-get,
# as you and offline: a file: repo stands in for Ubuntu's, and a local server answers 403 as a third party.

load helpers

setup() {
  command -v apt-get >/dev/null || skip "needs apt-get"
  local apt="$BATS_TEST_TMPDIR/apt"
  mkdir -p "$apt/state/lists/partial" "$apt/cache/archives/partial" "$apt/sources" "$apt/conf" "$apt/repo" "$BATS_TEST_TMPDIR/bin"
  touch "$apt/status"

  local name
  for name in bubblewrap socat bats shellcheck; do
    printf 'Package: %s\nVersion: 1.0\nArchitecture: all\nFilename: %s.deb\nSize: 1\n\n' "$name" "$name"
  done >"$apt/repo/Packages"
  printf 'Types: deb\nURIs: file:%s\nSuites: ./\nTrusted: yes\n' "$apt/repo" >"$apt/sources/ubuntu.sources"

  REQUESTS="$BATS_TEST_TMPDIR/requests"
  touch "$REQUESTS"
  # fd 3 is bats' own, and bats waits for whatever still holds it.
  python3 - "$BATS_TEST_TMPDIR/port" "$REQUESTS" >"$BATS_TEST_TMPDIR/server.log" 2>&1 3>&- <<'SERVER' &
import http.server, os, sys

class Forbidden(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        with open(sys.argv[2], "a") as requests:
            requests.write(self.path + "\n")
        self.send_response(403)
        self.send_header("Content-Length", "0")
        self.end_headers()

server = http.server.HTTPServer(("127.0.0.1", 0), Forbidden)
with open(sys.argv[1] + ".new", "w") as port:
    port.write(str(server.server_port))
os.rename(sys.argv[1] + ".new", sys.argv[1])
server.serve_forever()
SERVER
  SERVER_PID=$!
  local tries=0
  until [ -f "$BATS_TEST_TMPDIR/port" ]; do
    [ "$((tries += 1))" -le 100 ] || { cat "$BATS_TEST_TMPDIR/server.log"; return 1; }
    sleep 0.1
  done
  echo "deb http://127.0.0.1:$(cat "$BATS_TEST_TMPDIR/port")/prod noble main" >"$apt/sources/microsoft-prod.list"

  # Nothing of the machine's own apt set-up: no sources, settings or proxy.
  cat >"$apt/apt.conf" <<CONF
Dir::State "$apt/state";
Dir::State::status "$apt/status";
Dir::Cache "$apt/cache";
Dir::Etc::main "/dev/null";
Dir::Etc::parts "$apt/conf";
Dir::Etc::sourcelist "/dev/null";
Dir::Etc::sourceparts "$apt/sources";
Debug::NoLocking "true";
APT::Sandbox::User "$(id -un)";
APT::Get::Simulate "true";
Acquire::Retries "0";
CONF
  export APT_CONFIG="$apt/apt.conf"
  export APT_UBUNTU_SOURCES="$apt/sources/ubuntu.sources"
  unset http_proxy HTTP_PROXY

  printf '#!/bin/sh\nexec "$@"\n' >"$BATS_TEST_TMPDIR/bin/sudo"
  chmod +x "$BATS_TEST_TMPDIR/bin/sudo"
  export PATH="$BATS_TEST_TMPDIR/bin:$PATH"
}

teardown() {
  [ -z "${SERVER_PID:-}" ] || kill "$SERVER_PID"
}

@test "control: a plain apt-get update fails on the third party's 403" {
  run apt-get update
  [ "$status" -eq 100 ]
  [[ "$output" == *"403"*"Forbidden"* ]]
  [ -s "$REQUESTS" ]
}

@test "installs from the Ubuntu sources without asking the third party" {
  run "$REPO_ROOT/.github/apt-install.sh" bubblewrap socat
  [ "$status" -eq 0 ]
  [[ "$output" == *"Inst bubblewrap"* ]]
  [[ "$output" == *"Inst socat"* ]]
  [ ! -s "$REQUESTS" ]
}

@test "no workflow's apt lines ask the third party" {
  local workflow lines found=""
  for workflow in "$REPO_ROOT"/.github/workflows/*.yml; do
    # Only the apt lines: the rest of their steps needs a real runner.
    lines="$(sed -n '/^[[:space:]]*#/d; /apt-get\|apt-install\.sh/s/^[[:space:]]*\(- \)\{0,1\}\(run: \)\{0,1\}//p' "$workflow")"
    [ -n "$lines" ] || continue
    found+=" ${workflow##*/}"
    : >"$REQUESTS"
    echo "$workflow: $lines"
    # As Actions runs a step, from the checkout.
    cd "$REPO_ROOT"
    run bash -eo pipefail -c "$lines"
    echo "$output"
    [ "$status" -eq 0 ]
    [ ! -s "$REQUESTS" ]
  done
  # Finding no lines to run must not pass.
  local expected
  for expected in ci.yml prompt-evals.yml skill-evals.yml; do
    [[ " $found " == *" $expected "* ]]
  done
}

@test "a missing Ubuntu sources file stops it" {
  APT_UBUNTU_SOURCES="$BATS_TEST_TMPDIR/none.sources" run "$REPO_ROOT/.github/apt-install.sh" socat
  [ "$status" -ne 0 ]
  [[ "$output" == *"no Ubuntu sources at $BATS_TEST_TMPDIR/none.sources"* ]]
}

@test "a package the Ubuntu sources don't have fails it" {
  run "$REPO_ROOT/.github/apt-install.sh" bubblewrap no-such-package
  [ "$status" -ne 0 ]
  [[ "$output" == *"Unable to locate package no-such-package"* ]]
}
