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
from ..pipeline import REPO_PAIRS, own_pairs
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


def _own_map(root: Path) -> Path:
    """Your map for this repo. A worktree takes the folder name of the main checkout, or of the git folder where there is none."""
    git_folder, shared = shell("git", "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir", cwd=root).splitlines()
    main = root if git_folder == shared else Path(shell("git", "worktree", "list", "--porcelain", "-z", cwd=root).split("\0")[0].removeprefix("worktree "))
    return own_pairs(main.name)


def _own_text(file: Path) -> str:
    """What your map holds, or an empty string where there is none. A link to nothing is a fault, as a map was meant to be there."""
    try:
        return _text(file.read_bytes())
    except FileNotFoundError as gone:
        if broken := next((place for place in (file, *file.parents) if place.is_symlink() and not place.exists()), None):
            raise ToolError(f"`{file}` can't be read: `{broken}` is a link to nothing") from gone
        return ""
    except OSError as bad:
        raise ToolError(f"`{file}` can't be read: {bad}") from bad


def _pairs(source: str, text: str) -> list[Any]:
    try:
        table = tomllib.loads(text)
    except (ValueError, RecursionError) as bad:
        raise ToolError(f"`{source}` isn't valid TOML: {bad}") from bad
    if set(table) - {"pair"} or not isinstance(table.get("pair", []), list):
        raise ToolError(f"`{source}` holds only `[[pair]]` tables. It has: {', '.join(table)}.")
    return table.get("pair", [])


def _name(pair: Any) -> str | None:
    name = pair.get("name") if isinstance(pair, dict) else None
    return name if isinstance(name, str) else None


def pairs_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> int:
    if argv[1:] and (len(argv) != 3 or argv[1] != "--base" or not argv[2]):
        raise ToolError(f"Say `workshop {USAGE}`.")
    root = Path(shell("git", "rev-parse", "--show-toplevel", cwd=Path.cwd()).strip()).resolve()
    own = _own_map(root)
    shared = _pairs(REPO_PAIRS, _read(root, REPO_PAIRS)[1] if os.path.lexists(root / REPO_PAIRS) else "")
    mine = _pairs(str(own), _own_text(own))
    replaced = {_name(pair) for pair in mine} - {None}
    pairs = [(REPO_PAIRS, number, pair) for number, pair in enumerate(shared, 1) if _name(pair) not in replaced]
    pairs += [(str(own), number, pair) for number, pair in enumerate(mine, 1)]
    if not pairs:
        print(f"This repo has no map of pairs in `{REPO_PAIRS}` or `{own}`, so there is nothing to check.")
        return 0
    fork, broken = _fork(engine, root, argv[2] if argv[1:] else ""), []
    for source, number, pair in pairs:
        name, faults = _name(pair), _faults(root, fork, pair)
        broken += [source] if faults else []
        for fault in faults:
            print(f"`{source}`: Pair {number}{f' {name!r}' if name is not None else ''}: {fault}.")
    maps = " or ".join(f"`{source}`" for source in dict.fromkeys(broken))
    print(f"{len(pairs)} checked against {fork[:12]}, {len(broken)} failed." + (f" Where a pair is out of date, fix or delete it in {maps}." if broken else ""))
    return 1 if broken else 0


COMMANDS = {"pairs": Command(USAGE, 0, pairs_command, reads=True)}
