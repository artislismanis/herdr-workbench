"""Fails where a branch changes one copy of a hand-copied value and leaves the other: pairs.md."""

import os
import re
import subprocess
import tomllib
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

from ..checkouts import default_branch
from ..engine import Engine
from ..pipeline import REPO_PAIRS
from ..shell import ToolError, run as shell
from ..tools import tracking_ref
from . import Command

USAGE = "pairs [--base <ref>]"
SHAPE = "it needs a `name`, and two `sides` that each have a `file` and a `pattern`"


def _fork(engine: Engine, root: Path, ref: str) -> str:
    """The commit where the branch left `ref`, else the base of the run in this worktree, else the default branch of origin."""
    if not ref:
        runs = [run for run in engine.store.all() if run.worktree and Path(run.worktree).resolve() == root]
        if not (base := max(runs, key=lambda run: run.begun).base if runs else default_branch(root, "")):
            raise ToolError("Can't tell the default branch of origin. Name the base with `--base <ref>`.")
        ref = tracking_ref(base)
    try:
        return shell("git", "merge-base", "--", ref, "HEAD", cwd=root).strip()
    except ToolError as failed:
        raise ToolError(f"Can't find the commit where this branch left its base, `{ref}`. Name the base with `--base <ref>`. {failed}") from failed


def _read(root: Path, file: str) -> tuple[Path, str]:
    """A file of the repo as it is on disk, with its real place. Raises with why it can't be read."""
    if PurePosixPath(file).is_absolute() or ".." in PurePosixPath(file).parts:
        raise ToolError(f"`{file}` must be a path from the root of the repo, with no `..`")
    try:
        real = Path(os.path.realpath(root / file))
        if not real.is_relative_to(root):
            raise ToolError(f"`{file}` is a link that leads out of the repo")
        if not real.is_file():
            raise ToolError(f"`{file}` is missing or isn't a file")
        return real.relative_to(root), _text(real.read_bytes())
    except (OSError, ValueError) as bad:  # a ValueError is a null byte in the path
        raise ToolError(f"`{file}` can't be read: {bad}") from bad


def _read_at(root: Path, commit: str, file: str) -> str:
    """The same file at a commit, or an empty string where the commit has none."""
    wanted = f"{commit}:{PurePosixPath(file)}".encode()
    done = subprocess.run(["git", "cat-file", "--batch", "--follow-symlinks", "-z"], cwd=root, input=wanted + b"\0", capture_output=True)
    if done.returncode:
        raise ToolError(f"`{file}` can't be read at {commit[:12]}: {done.stderr.decode(errors='replace').strip()}")
    if done.stdout == wanted + b" missing\n":
        return ""
    if not (head := re.match(rb"[0-9a-f]+ blob \d+\n", done.stdout)):
        raise ToolError(f"`{file}` isn't a plain file at {commit[:12]}, or is behind a link git can't follow. For a link, put the real path in the map. Otherwise leave the pair out until the base has the file")
    return _text(done.stdout[head.end() : -1])


def _text(data: bytes) -> str:
    return data.decode(errors="backslashreplace").replace("\r\n", "\n")


def _side(root: Path, fork: str, side: dict[str, str]) -> tuple[set[str], set[str]]:
    """The values of one side at the fork and as they are. Raises where the side can't be checked."""
    file = side["file"]
    place, text = _read(root, file)
    if str(place) not in shell("git", "--literal-pathspecs", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", str(place), cwd=root).split("\0"):
        raise ToolError(f"`{file}` isn't a file git would commit here, so there is no older copy to compare")
    try:
        pattern = re.compile(side["pattern"], re.MULTILINE)
    except (re.error, ValueError, OverflowError, RecursionError) as bad:
        raise ToolError(f"the pattern for `{file}` isn't a valid regular expression: {bad}") from bad

    def values(text: str) -> set[str]:
        return {value for match in pattern.finditer(text) if (value := match[1 if pattern.groups else 0])}

    if not (now := values(text)):
        raise ToolError(f"the pattern for `{file}` finds no value in it")
    return values(_read_at(root, fork, file)), now


def _faults(root: Path, fork: str, pair: Any) -> list[str]:
    sides = pair.get("sides") if isinstance(pair, dict) else None
    if not isinstance(sides, list) or len(sides) != 2 or not all(isinstance(side, dict) for side in sides) or not all(isinstance(word, str) and word.strip() for word in (pair.get("name"), *(side.get(key) for side in sides for key in ("file", "pattern")))):
        return [SHAPE]
    found, faults = [], []
    for side in sides:
        try:
            found.append((side["file"], *_side(root, fork, side)))
        except ToolError as why:
            faults.append(str(why))
    if faults:
        return faults
    (_, was, now), (_, other_was, other_now) = found
    if not was or not other_was or now == other_now or (was == now) == (other_was == other_now):
        return []
    (moved, old, new), (left, _, stale) = found if was != now else reversed(found)
    return [f"`{moved}` went from {_said(old)} to {_said(new)}, but `{left}` still has {_said(stale)}. Change both, or neither"]


def _said(values: set[str]) -> str:
    return ", ".join(map(repr, sorted(values)))


def _pairs(root: Path) -> list[Any]:
    if not os.path.lexists(root / REPO_PAIRS):
        return []
    try:
        table = tomllib.loads(_read(root, REPO_PAIRS)[1])
    except (ValueError, RecursionError) as bad:
        raise ToolError(f"`{REPO_PAIRS}` isn't valid TOML: {bad}") from bad
    if set(table) - {"pair"} or not isinstance(table.get("pair", []), list):
        raise ToolError(f"`{REPO_PAIRS}` holds only `[[pair]]` tables. It has: {', '.join(table)}.")
    return table.get("pair", [])


def pairs_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> int:
    if argv[1:] and (len(argv) != 3 or argv[1] != "--base" or not argv[2]):
        raise ToolError(f"Say `workshop {USAGE}`.")
    root = Path(shell("git", "rev-parse", "--show-toplevel", cwd=Path.cwd()).strip()).resolve()
    if not (pairs := _pairs(root)):
        print(f"This repo has no map of pairs in `{REPO_PAIRS}`, so there is nothing to check.")
        return 0
    fork, broken = _fork(engine, root, argv[2] if argv[1:] else ""), 0
    for number, pair in enumerate(pairs, 1):
        name, faults = pair.get("name") if isinstance(pair, dict) else None, _faults(root, fork, pair)
        broken += bool(faults)
        for fault in faults:
            print(f"Pair {number}{f' {name!r}' if isinstance(name, str) else ''}: {fault}.")
    print(f"{len(pairs)} checked against {fork[:12]}, {broken} failed." + (f" Where a pair is out of date, fix or delete it in `{REPO_PAIRS}`." if broken else ""))
    return 1 if broken else 0


COMMANDS = {"pairs": Command(USAGE, 0, pairs_command, reads=True)}
