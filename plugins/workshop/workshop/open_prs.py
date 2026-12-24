"""One read of every open PR of the repos in the config, saved for the tick and `workshop focus`: features/github_limit.md."""

import fcntl
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .backlog import repo_scope
from .etags import _fits
from .prs import ask
from .shell import ToolError
from .store import write_json
from .tools import HEALTH, _finished, _health, _rollup

FILE, LOCK = "open-prs.json", "open-prs.lock"
FOCUS_AGE, TICK_AGE = 300, 120  # seconds
TIMEOUT = 30  # seconds a page may take, as other processes wait for it
PAGE, PAGES = 50, 4  # GitHub prices 50 PRs with their checks at one point
SHAPE = {"read_at": float, "prs": [{"url": str, "state": str, "draft": bool, "mergeable": str, "head": str, "checks": [{"name": str, "state": str, "link": str}], "checks_done": float}]}


def shared(root: Path, cfg: dict[str, Any], clock: Callable[[], float] = time.time, max_age: float = 0) -> dict[str, dict[str, Any]]:
    """The health of each open PR by URL, from the file or one new read. A PR it lacks can still be open, so read that one on its own.

    With no `max_age`, only a read that began after this call will do.
    """
    asked = clock()
    found = _saved(root, asked, max_age, asked)
    if not found:
        if not (scope := repo_scope(cfg)):  # a search with no repo in it takes in all of GitHub
            return {}
        with (root / LOCK).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            found = _saved(root, clock(), max_age, asked)  # another process can have asked meanwhile
            if not found:
                found = {"read_at": float(clock()), "prs": _read(scope)}
                write_json(root / FILE, found)
    return {pr["url"]: pr for pr in found["prs"]}


def _saved(root: Path, now: float, max_age: float, asked: float) -> dict[str, Any] | None:
    try:
        found = json.loads((root / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):  # none, or a damaged one: a new read writes it again
        return None
    if not _fits(found, SHAPE) or found["read_at"] > now:
        return None
    return found if (now - found["read_at"] <= max_age if max_age else found["read_at"] > asked) else None


def _read(scope: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    after = ""
    try:
        for _ in range(PAGES):
            page = _page(f"prs: search(query: {json.dumps(f'is:open is:pr {scope}')}, type: ISSUE, first: {PAGE}{after}) {{ pageInfo {{ hasNextPage endCursor }} nodes {{ ... on PullRequest {{ url {HEALTH} }} }} }}")
            for pr in filter(None, page["nodes"]):
                if (checks := _rollup(pr)) is not None:
                    found.append({"url": pr["url"]} | _health(pr | {"statusCheckRollup": checks}) | {"checks_done": _finished(checks)})
            if not page["pageInfo"]["hasNextPage"]:
                break
            after = f", after: {json.dumps(page['pageInfo']['endCursor'])}"
        if not _fits(found, SHAPE["prs"]):
            raise ValueError("a field has the wrong type")
    except (KeyError, TypeError, ValueError, AttributeError) as wrong:
        raise ToolError(f"GitHub's answer on the open PRs can't be read: {wrong!r}") from wrong
    return found


def _page(body: str) -> dict[str, Any]:
    """One page of the search. Where GitHub refuses a part, `gh` fails but prints the rest. Each PR with an error in it is left out, as a check GitHub hides reads as no check."""
    try:
        return ask(body, timeout=TIMEOUT)["prs"]
    except ToolError as failed:
        try:
            reply = json.loads(failed.out)
            broken = {error["path"][2] for error in reply["errors"]}  # prs, nodes, then its place in them
            page = reply["data"]["prs"]
            return page | {"nodes": [pr for at, pr in enumerate(page["nodes"]) if at not in broken]}
        except (KeyError, TypeError, ValueError, IndexError):
            raise failed from None
