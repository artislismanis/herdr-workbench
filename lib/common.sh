# shellcheck shell=bash
# Helpers sourced by install.sh. Every write goes through install_file,
# ensure_symlink, ensure_top_block, ensure_bottom_block or remove_left_over, so
# --dry-run and --check cover all of them.

if [ -t 1 ]; then
  C_DIM=$'\033[2m' C_GRN=$'\033[32m' C_YLW=$'\033[33m' C_RED=$'\033[31m' C_RST=$'\033[0m'
else
  C_DIM='' C_GRN='' C_YLW='' C_RED='' C_RST=''
fi

log()  { printf '%s\n' "$*"; }
ok()   { printf '%s✓%s %s\n' "$C_GRN" "$C_RST" "$*"; }
skip() { printf '%s· %s%s\n' "$C_DIM" "$*" "$C_RST"; }
warn() { printf '%s! %s%s\n' "$C_YLW" "$*" "$C_RST" >&2; }
die()  { printf '%s✗ %s%s\n' "$C_RED" "$*" "$C_RST" >&2; exit 1; }

# MODE is install, dry-run or check. DRIFT counts files that differ from the
# repo; --check exits non-zero when it is above zero.
MODE=install
DRIFT=0

# Shared by both writers: report, or replace dst with the prepared tmp file.
_apply() {
  local tmp="$1" dst="$2" mode="$3"
  if [ -f "$dst" ] && cmp -s "$tmp" "$dst" && [ "$(stat -c %a "$dst")" = "$mode" ]; then
    rm -f "$tmp"
    skip "$dst up to date"
    return 0
  fi
  case "$MODE" in
    check)   rm -f "$tmp"; DRIFT=$((DRIFT + 1)); warn "$dst differs from the repo" ;;
    dry-run) rm -f "$tmp"; log "${C_DIM}  would write $dst${C_RST}" ;;
    install)
      mkdir -p "$(dirname "$dst")"
      chmod "$mode" "$tmp"
      mv -f "$tmp" "$dst"
      ok "wrote $dst"
      ;;
  esac
}

# install_file <src> <dst> <mode>: dst is ours; refresh it whenever it drifts.
install_file() {
  local src="$1" dst="$2" mode="$3" tmp
  tmp="$(mktemp "${TMPDIR:-/tmp}/herdr-workshop.XXXXXX")"
  cp "$src" "$tmp"
  _apply "$tmp" "$dst" "$mode"
}

# ensure_symlink <target> <dst>: dst is ours; repoint it whenever it drifts.
ensure_symlink() {
  local target="$1" dst="$2"
  if [ "$(readlink "$dst")" = "$target" ]; then
    skip "$dst up to date"
    return 0
  fi
  case "$MODE" in
    check)   DRIFT=$((DRIFT + 1)); warn "$dst doesn't link to the repo" ;;
    dry-run) log "${C_DIM}  would link $dst${C_RST}" ;;
    install)
      mkdir -p "$(dirname "$dst")"
      ln -sfn "$target" "$dst"
      ok "linked $dst"
      ;;
  esac
}

# remove_left_over <dir>: a folder of ours from before a rename. A link goes,
# and what it points at stays.
remove_left_over() {
  [ -d "$1" ] || [ -L "$1" ] || return 0
  case "$MODE" in
    check)   DRIFT=$((DRIFT + 1)); warn "$1 is left from before the rename" ;;
    dry-run) log "${C_DIM}  would remove $1${C_RST}" ;;
    install) rm -rf "$1"; ok "removed $1" ;;
  esac
}

# through_link <path>: where a file shared with its owner really is. A
# dotfiles manager may link it, and writing the link would cut it loose.
through_link() {
  if [ -L "$1" ]; then readlink -f "$1"; else printf '%s\n' "$1"; fi
}

# _block_closed <begin> <end> <dst>: a begin marker with no end after it would
# take everything below it as our block, so the install stops there instead.
_block_closed() {
  [ -f "$3" ] || return 0
  awk -v b="$1" -v e="$2" '$0 == b { open = 1 } $0 == e { open = 0 } END { exit open }' "$3" ||
    die "$3 has the line '$1' but no end marker '$2' after it; put that line back below our block"
}

# _outside_block <begin> <end> <dst>: dst without our block. Before the repo
# was renamed, the block was marked herdr-workbench, so a block under that
# name goes too.
_outside_block() {
  [ -f "$3" ] || return 0
  awk -v b="$1" -v e="$2" -v ob="${1/herdr-workshop:/herdr-workbench:}" -v oe="${2/herdr-workshop:/herdr-workbench:}" \
    '$0 == b || $0 == ob { skip = 1; next } $0 == e || $0 == oe { skip = 0; next } !skip' "$3"
}

# ensure_top_block <marker> <src> <dst>: dst is shared with its owner. Keep our
# block, delimited by marker lines, as the first thing in the file and leave
# everything below it alone. First in the file because a TOML key after a
# [table] header belongs to that table.
ensure_top_block() {
  local marker="$1" src="$2" dst tmp mode=644
  dst="$(through_link "$3")"
  local begin="# >>> $marker >>>" end="# <<< $marker <<<"
  _block_closed "$begin" "$end" "$dst"
  tmp="$(mktemp "${TMPDIR:-/tmp}/herdr-workshop.XXXXXX")"
  {
    printf '%s\n' "$begin"
    cat "$src"
    printf '%s\n' "$end"
    _outside_block "$begin" "$end" "$dst"
  } >"$tmp"
  [ -f "$dst" ] && mode="$(stat -L -c %a "$dst")"
  _apply "$tmp" "$dst" "$mode"
}

# ensure_bottom_block <marker> <src> <dst> [validate]: like ensure_top_block,
# but our block goes last, for files whose settings are all [tables]: a table
# at the end can't capture settings of yours. validate, if given, is called
# with the prepared file and must succeed before anything is written.
ensure_bottom_block() {
  local marker="$1" src="$2" dst validate="${4:-}" tmp mode=644
  dst="$(through_link "$3")"
  local begin="# >>> $marker >>>" end="# <<< $marker <<<"
  _block_closed "$begin" "$end" "$dst"
  tmp="$(mktemp "${TMPDIR:-/tmp}/herdr-workshop.XXXXXX")"
  {
    _outside_block "$begin" "$end" "$dst"
    printf '%s\n' "$begin"
    cat "$src"
    printf '%s\n' "$end"
  } >"$tmp"
  if [ -n "$validate" ] && ! "$validate" "$tmp"; then
    rm -f "$tmp"
    die "$dst would be invalid with our block; fix the settings above it (a table can't appear twice)."
  fi
  [ -f "$dst" ] && mode="$(stat -L -c %a "$dst")"
  _apply "$tmp" "$dst" "$mode"
}

# The number after the tool's own name in its --version output, else the first
# x.y.z on any line. x.y reads as x.y.0. Prints nothing when none reads.
tool_version() {
  local out found name="${1##*/}"
  out="$(timeout 5 "$1" --version 2>&1 || true)"
  found="$(grep -ioE "(^|[^[:alnum:]_])${name}[[:space:]]+(version[[:space:]]+)?v?[0-9]+\.[0-9]+(\.[0-9]+)?" <<<"$out" | head -n1 | grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?$' || true)"
  [ -n "$found" ] || found="$(grep -oE '[0-9]+\.[0-9]+(\.[0-9]+)?' <<<"$out" | head -n1 || true)"
  [ -z "$found" ] || { [[ "$found" == *.*.* ]] || found="$found.0"; printf '%s' "$found"; }
}

# True when $1 is at or above $2, compared by number part by part.
version_at_least() { printf '%s\n%s\n' "$2" "$1" | sort -V -C; }

# Stops on a herdr, wt, hunk or gh below its minimum in pins, before anything is
# written. A missing tool and a version it cannot read only warn. --check lists each tool.
check_tools() {
  local row name bin min url path found out bad=0
  for row in "herdr:HERDR_MIN:herdrdev/herdr" "wt:WT_MIN:max-sixty/worktrunk" "hunk:HUNK_MIN:modem-dev/hunk" "gh:GH_MIN:cli/cli"; do
    IFS=: read -r bin name url <<<"$row"
    min="${!name}"
    url="https://github.com/$url/releases"
    if ! path="$(command -v "$bin")"; then
      if [ "$bin" = hunk ]; then
        warn "hunk is not installed (minimum $min), so reviews cannot open. Releases: $url"
      elif [ "$MODE" = check ]; then
        skip "$bin not installed (minimum $min)"
      fi
      continue
    fi
    found="$(tool_version "$path")"
    if [ -z "$found" ]; then
      out="$(timeout 5 "$path" --version 2>&1 | head -n1 || true)"
      warn "$bin at $path printed no version I can read: \"$out\". The minimum is $min. Releases: $url"
    elif ! version_at_least "$found" "$min"; then
      warn "$bin $found at $path is older than the minimum $min. Upgrade from $url"
      bad=$((bad + 1))
    elif [ "$MODE" = check ]; then
      ok "$bin $found at $path (minimum $min)"
    fi
  done
  [ "$bad" -eq 0 ] || die "$bad tool(s) too old. Nothing was changed."
}
