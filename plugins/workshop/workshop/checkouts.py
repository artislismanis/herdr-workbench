"""Keeps the main checkout of each repo level with GitHub, by a fast-forward and nothing else. docs/how-to/run-on-a-schedule.md says when it leaves one alone."""

import os
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .engine_base import STOPS
from .shell import ToolError, run
from .store import Store

if TYPE_CHECKING:
    from .engine import Engine

KEY = "checkout"
STATE = "checkouts.json"  # each repo: when it was last fetched, whether that failed, and the reason it was last left alone
MERGED = "checkouts-merged.json"  # each repo: when a PR of it merged. Kept apart from STATE, as a merge and a tick write them at once
EVERY = 3600
FETCH_LIMIT = 30
ALL_FETCHES = 120
WORKERS = 8
SKIPPED = "ran out of time"


def bad_setting(cfg: dict[str, Any]) -> bool:
    return not isinstance(cfg.get("update_checkouts", True), bool)


def mark_merged(store: Store, repo: str, at: float) -> None:
    """A merge makes its repo due on the next sync, without waiting out the hour."""
    store.write(MERGED, store.read(MERGED) | {repo: at})


def git(path: Path, *argv: str) -> str:
    return run("git", "-C", str(path), *argv).strip()


def default_branch(path: Path, base: str) -> str:
    try:
        return git(path, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/")
    except ToolError:
        return base


def fetch(path: Path, branch: str, deadline: float) -> str:
    """What went wrong, or an empty string. A prompt for a login fails, as the command has no terminal and no stdin."""
    left = deadline - time.monotonic()
    if left < 1:
        return SKIPPED
    try:
        run("git", "-C", str(path), "fetch", "--quiet", "--no-tags", "origin", branch, timeout=min(FETCH_LIMIT, left), env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except ToolError as failed:
        return str(failed)
    return ""


def left_alone(engine: "Engine", path: Path, branch: str, remote: str) -> str:
    """Why the checkout isn't moved, or an empty string. It names no file and no count, so the reason stays the same while those change."""
    current = git(path, "branch", "--show-current")
    if current != branch:
        return f"on branch {current}" if current else "on a detached HEAD"
    if git(path, "rev-list", "--count", f"{remote}..{branch}") != "0":
        return "has commits that aren't on GitHub"
    return "has edits" if engine.tools.changes(path) else ""


def clobbered(path: Path, remote: str) -> list[str]:
    """Ignored paths in the checkout that an incoming commit would overwrite or delete: the same path, one inside a path that arrives as a file, or one that arrives as a folder over an ignored file."""
    def listed(*argv: str) -> list[str]:
        return [name for name in run("git", "-C", str(path), *argv, "-z").split("\0") if name]

    ignored = listed("ls-files", "-o", "-i", "--exclude-standard")
    added = listed("diff", "--name-only", "--no-renames", "--diff-filter=A", "HEAD", remote)
    return sorted(p for p in ignored if any(a == p or a.startswith(p + "/") or p.startswith(a + "/") for a in added))


def settle(engine: "Engine", name: str, path: Path, branch: str, said: str) -> str:
    """Moves the checkout where nothing stops it, and returns the reason it was left alone, if any."""
    remote = f"origin/{branch}"
    if git(path, "rev-list", "--count", f"{branch}..{remote}") == "0":
        return ""
    reason = left_alone(engine, path, branch, remote)
    files = [] if reason else clobbered(path, remote)
    if files:
        reason = "has ignored files that new commits add"
    if reason:
        if reason != said:
            engine.store.note(name, KEY, "checkout_left", reason=reason)
            engine.tools.notify(f"{name}: checkout not updated", f"GitHub has new commits on {branch}, but the checkout {reason}" + (f": {', '.join(files)}." if files else "."))
        return reason
    was = git(path, "rev-parse", "HEAD")
    # Hooks off, as nobody is watching a post-merge hook run.
    git(path, "-c", "core.hooksPath=/dev/null", "merge", "--ff-only", "--quiet", remote)
    engine.store.note(name, KEY, "checkout_moved", branch=branch, was=was, now=git(path, "rev-parse", "HEAD"))
    return ""


def sync_checkouts(engine: "Engine", cfg: dict[str, Any], clock: Callable[[], float] | None = None) -> None:
    """Fetches each repo that is due, together and within ALL_FETCHES, then moves the checkouts that can be. Runs outside the lock."""
    from .updates import CHECKOUT  # updates pulls in the engine, which imports this module

    now = (clock or engine.clock)()
    state, merged = engine.store.read(STATE), engine.store.read(MERGED)
    due: dict[str, Path] = {}
    for name, repo in cfg.get("repos", {}).items():
        path = Path(repo["path"]).expanduser()
        if path.resolve() == CHECKOUT:
            continue
        last = state.get(name, {}).get("fetched", 0)
        if merged.get(name, 0) > last or now - last >= EVERY:
            due[name] = path
    if not due:
        return
    branches = {name: default_branch(path, cfg["repos"][name].get("base", "main")) for name, path in due.items()}
    deadline = time.monotonic() + ALL_FETCHES
    with ThreadPoolExecutor(min(WORKERS, len(due))) as pool:
        errors = dict(zip(due, pool.map(lambda name: fetch(due[name], branches[name], deadline), due)))
    for name, path in due.items():
        entry = state.get(name, {})
        if errors[name] == SKIPPED:
            continue
        entry |= {"fetched": now}
        try:
            if errors[name]:
                raise ToolError(errors[name])
            if cfg.get("update_checkouts", True):
                entry["said"] = settle(engine, name, path, branches[name], entry.get("said", ""))
        except STOPS as failed:
            if not entry.get("failed"):
                engine.store.note(name, KEY, "check_failed", reason=str(failed))
            entry["failed"] = True
        else:
            entry["failed"] = False
        state[name] = entry
    engine.store.write(STATE, state)
