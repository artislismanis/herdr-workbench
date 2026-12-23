"""GitHub's hourly limit: every call waits until GitHub answers again, and the log says who used the points."""

import contextlib
import fcntl
import json
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from .. import shell
from ..events import Event, Field

FILE = "github.json"  # the hold, and the points since the last entry
HOUR = 3600
PROBES = {"graphql": ["gh", "api", "graphql", "-f", "query=query { viewer { login } }", "-i"], "rest": ["gh", "api", "user", "-i"]}  # one point each
HEADERS = re.compile(r"(?im)^x-ratelimit-(used|reset): *(\d+)")
GRAPHQL = ("issue", "pr", "repo", "label")
REST = (["pr", "diff"], ["label", "create"])


def price(argv: Sequence[str], out: str) -> tuple[str, int] | None:
    """The pool a call took from and its points. Only a reply that asks for `rateLimit` states them: any other counts the least GitHub charges."""
    words = list(argv[1:3])
    if words == ["api", "graphql"]:
        try:
            return "graphql", int(json.loads(out)["data"]["rateLimit"]["cost"])
        except (ValueError, KeyError, TypeError):
            return "graphql", 1
    if words[:1] in (["api"], ["run"]) or words in REST:
        return "rest", 1
    return ("graphql", 1) if words and words[0] in GRAPHQL else None


class Meter:
    """Several processes write FILE, so each change to it holds a lock."""

    def __init__(self, root: Path, clock: Callable[[], float] = time.time, probes: bool = False) -> None:
        self.root, self.clock, self.probes = root, clock, probes

    def read(self) -> dict[str, Any]:
        try:
            found = json.loads((self.root / FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) and isinstance(found.get("hold", {}), dict) else {}

    @contextlib.contextmanager
    def _changing(self) -> Iterator[dict[str, Any]]:
        from ..store import write_json  # here, as store.py loads the feature files

        with (self.root / "github.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.read()
            yield state
            write_json(self.root / FILE, state)

    def _look(self, pool: str) -> tuple[bool, int]:
        """One real call: whether GitHub answered it, and when the limit resets. Only two headers of the reply are kept."""
        argv = PROBES[pool]
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return False, 0
        found = {name.lower(): int(value) for name, value in HEADERS.findall(done.stdout)}
        if done.returncode == 0:
            self.answered(argv, done.stdout, lift=True)
        if {"used", "reset"} <= found.keys():
            self._count(pool, found)
        return done.returncode == 0, found.get("reset", 0)

    def _count(self, pool: str, found: dict[str, int]) -> None:
        """Adds what GitHub counts since the last reply that said."""
        try:
            with self._changing() as state:
                seen, used = state.setdefault("seen", {}), state.setdefault("used", {})
                if before := seen.get(pool):
                    gained = found["used"] - before["used"] if found["reset"] == before["reset"] else found["used"]
                else:  # or calls placed before the first look come off `unplaced`
                    gained = sum(state.get("spent", {}).get(pool, {}).values())
                used[pool] = used.get(pool, 0) + max(gained, 0)
                seen[pool] = found
        except OSError as failed:
            print(f"workshop: GitHub points aren't counted: {failed}", file=sys.stderr)

    def held(self) -> bool:
        """Whether the limit still holds. A tick asks GitHub once."""
        hold = self.read().get("hold")
        if not hold or hold["latest"] <= self.clock():
            return False
        if self.probes:
            self.probes = False
            if self._look(hold["pool"])[0]:
                return False
        return True

    def hold(self, argv: Sequence[str]) -> None:
        """Refuses a call while the limit holds, so GitHub isn't asked."""
        if self.held():
            latest = self.read().get("hold", {}).get("latest", 0.0)
            held = shell.Limited(f"gh {argv[1] if len(argv) > 1 else ''} failed: GitHub's hourly rate limit is used up, until {clock_time(latest)} at the latest")
            held.until = latest
            raise held

    def used_up(self, argv: Sequence[str]) -> float:
        """Starts the hold, and says the latest it can last."""
        now, self.probes = self.clock(), False
        pool = (price(argv, "") or ("graphql", 0))[0]
        reset = self._look(pool)[1]
        latest = reset if now < reset <= now + HOUR else now + HOUR
        try:
            with self._changing() as state:
                state["hold"] = {"pool": pool, "latest": latest}
        except OSError as failed:
            print(f"workshop: GitHub's limit isn't noted: {failed}", file=sys.stderr)
        return latest

    def answered(self, argv: Sequence[str], out: str, lift: bool = False) -> None:
        """GitHub answered, so a hold that has run out goes, and the points are counted."""
        found = price(argv, out)
        try:
            with self._changing() as state:
                if lift or state.get("hold", {}).get("latest", 0.0) <= self.clock():  # a call made before the refusal can end after it
                    state.pop("hold", None)
                if found:
                    spent = state.setdefault("spent", {}).setdefault(found[0], {})
                    spent[shell.CALLER] = spent.get(shell.CALLER, 0) + found[1]
        except OSError as failed:
            print(f"workshop: GitHub points aren't counted: {failed}", file=sys.stderr)

    def entry(self) -> dict[str, dict[str, int]]:
        """Reads what GitHub counts. Once an hour, the points by caller, with the rest as `unplaced`."""
        now = self.clock()
        if self.read().get("hold", {}).get("latest", 0.0) <= now:  # under a hold a tick sends one call, in `held`
            for pool in PROBES:
                self._look(pool)
        with self._changing() as state:
            since = state.setdefault("since", now)
            if now - since < HOUR:
                return {}
            spent, used = state.get("spent", {}), state.get("used", {})
            found = {pool: spent.get(pool, {}) | {"unplaced": max(used.get(pool, 0) - sum(spent.get(pool, {}).values()), 0)} for pool in PROBES}
            state.update(since=now, spent={}, used={})
        return found


def clock_time(at: float) -> str:
    return f"{datetime.fromtimestamp(at):%H:%M}"


def attach(root: Path, clock: Callable[[], float]) -> Meter:
    """The meter of this store, on the engine's clock."""
    if not (shell.METER and shell.METER.root == root):
        shell.METER = Meter(root)
    shell.METER.clock = clock
    return shell.METER


def start(root: Path, via: str, command: str) -> None:
    shell.METER = Meter(root)
    shell.CALLER = "board" if via == "board" or command == "board" else "tick" if command in ("tick", "advance") else "command"


def tick_ended(engine: Any, cfg: dict[str, Any]) -> None:
    if shell.METER and (found := shell.METER.entry()):
        engine.store.note("workshop", "github", "github_points", graphql=found["graphql"], rest=found["rest"])


EVENTS = {
    "github_points": Event(
        "2026-12-23",
        "The GitHub points used since the last such line, about an hour before, by caller. See features/github_limit.md.",
        {"graphql": Field("GraphQL points by `board`, `tick`, `step` and `command`, with what workshop can't place as `unplaced`"), "rest": Field("the same for REST")},
    )
}
