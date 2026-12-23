"""GitHub's hourly limit: every call waits until GitHub answers again, and the log says who used the points."""

import contextlib
import fcntl
import json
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
PROBES = {"graphql": ["gh", "api", "graphql", "-f", "query=query { viewer { login } }"], "rest": ["gh", "api", "user"]}  # one point each
POOLS = {"graphql": "graphql", "core": "rest"}  # GitHub's name for each limit, and the log's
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

    def _limits(self) -> dict[str, dict[str, int]]:
        """GitHub charges nothing for this read."""
        try:
            found = json.loads(subprocess.run(["gh", "api", "rate_limit"], capture_output=True, text=True, timeout=30).stdout)["resources"]
            return {label: {part: int(found[name][part]) for part in ("used", "remaining", "reset")} for name, label in POOLS.items()}
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            return {}

    def held(self) -> bool:
        """Whether the limit still holds. A tick asks GitHub once, as `gh api rate_limit` can say there's room while calls are refused."""
        hold = self.read().get("hold")
        if not hold or hold["latest"] <= self.clock():
            return False
        if self.probes:
            self.probes = False
            probe = PROBES[hold["pool"]]
            try:
                done = subprocess.run(probe, capture_output=True, text=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                return True
            if done.returncode == 0:
                self.answered(probe, done.stdout, lift=True)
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
        reset = self._limits().get(pool, {}).get("reset", 0)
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
        """Adds what GitHub counts since the last look. Once an hour, the points by caller, with the rest as `unplaced`."""
        now, limits = self.clock(), self._limits()
        with self._changing() as state:
            since = state.setdefault("since", now)
            seen, used = state.setdefault("seen", {}), state.setdefault("used", {})
            for label, pool in limits.items():
                if before := seen.get(label):
                    gained = pool["used"] - before["used"] if pool["reset"] == before["reset"] else pool["used"]
                else:  # or calls placed before the first look come off `unplaced`
                    gained = sum(state.get("spent", {}).get(label, {}).values())
                used[label] = used.get(label, 0) + max(gained, 0)
                seen[label] = {"used": pool["used"], "reset": pool["reset"]}
            if now - since < HOUR:
                return {}
            spent = state.get("spent", {})
            found = {label: spent.get(label, {}) | {"unplaced": max(used.get(label, 0) - sum(spent.get(label, {}).values()), 0)} for label in POOLS.values()}
            state.update(since=now, spent={}, used={})
        return found


def clock_time(at: float) -> str:
    return f"{datetime.fromtimestamp(at):%H:%M}"


def start(root: Path, via: str, command: str) -> None:
    shell.METER = Meter(root, probes=command == "tick")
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
