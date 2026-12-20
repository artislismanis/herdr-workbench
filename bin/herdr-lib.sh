# shellcheck shell=bash
# Lookups the herdr scripts share. Sourced, never run: it sets no shell option
# and runs nothing at source time.

# The herdr binary: HERDR_BIN_PATH where a pane sets it, else the one on PATH.
herdr() {
  if [ -n "${HERDR_BIN_PATH:-}" ]; then "$HERDR_BIN_PATH" "$@"; else command herdr "$@"; fi
}

# Prints the git root of the folder <pane> is in. On failure says so on stderr.
pane_repo() {
  local cwd top
  cwd="$(herdr pane get "$1" | jq -r '.result.pane.cwd')"
  top="$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null)" || {
    echo "Not in a git repository: $cwd." >&2
    return 1
  }
  printf '%s\n' "$top"
}

# A popup closes when its script exits, so hold it open: hold_and_exit <code> <message>.
hold_and_exit() {
  printf '%s Press a key to close.' "$2"
  read -rn1
  exit "$1"
}

# Looks up the PR of the current branch. Sets `pr` to the JSON of number plus
# the fields in $1 and `number` to its number. Returns 2 with no PR, and 1 with
# the GitHub error in `pr_err` on any other failure.
pr_number() {
  local err
  err="$(mktemp)"
  if pr="$(gh pr view --json "number${1:+,$1}" 2>"$err")"; then
    # shellcheck disable=SC2034 # read by the scripts that source this file
    number="$(jq -r .number <<<"$pr")"
    rm -f "$err"
    return 0
  fi
  pr_err="$(cat "$err")"
  rm -f "$err"
  case "$pr_err" in
    *"no pull requests found"*) return 2 ;;
    *) return 1 ;;
  esac
}
