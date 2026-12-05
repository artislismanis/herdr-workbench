"""What the watch on a delivered PR does next. It only decides, from what it's given, so each guard can be tested on its own."""

from dataclasses import dataclass
from typing import Any

from .engine import PUSHES, ci_state

WATCH_DAYS = 7


@dataclass(frozen=True)
class Facts:
    """What GitHub doesn't know: the repo's settings, and what's going on here."""

    on: bool = False  # the repo has watch = true
    stacked: bool = False  # the branch sits on another PR's, so restack handles its conflicts
    days: int = WATCH_DAYS
    now: float = 0.0
    other_run: bool = False  # another live run is on the PR
    working: bool = False  # the delivery's agent is at work
    rework: bool = False  # a plan from your self-review is waiting to be built
    unfinished: bool = False  # tracked changes or unpushed commits in the checkout, such as your self-review's
    full: bool = False  # max_active is reached, or the throttle holds


def fresh(repo: str, key: str, now: float) -> dict[str, Any]:
    """A PR's entry in watch.json. heads are the commits workshop pushed and those they replaced, as a read just after a push can still show the old one."""
    return {"repo": repo, "key": key, "since": now, "tried": {}, "pushes": {}, "heads": [], "ended": ""}


def cleared(entry: dict[str, Any], health: dict[str, Any]) -> dict[str, Any]:
    """The entry without the counts of issues that are over. A conflict is over once GitHub says the PR merges. CI's count stands, however often it passes, until someone else pushes."""
    over = set()
    if health["mergeable"] == "MERGEABLE":
        over.add("conflict")
    if health["head"] not in entry["heads"]:
        over.add("ci")
    return entry | {"pushes": {issue: tries for issue, tries in entry["pushes"].items() if issue not in over}}


def decide(health: dict[str, Any], entry: dict[str, Any], facts: Facts) -> tuple[str, str]:
    """`conflict` or `ci` to start that fix, `stop` to end the watch, with why, `spent` for an issue that's back after its last push, or nothing."""
    if health["state"] != "OPEN":
        return "stop", health["state"].lower()
    if not facts.on:
        return "stop", "turned off"
    if facts.now - entry["since"] >= facts.days * 86400:
        return "stop", "days up"
    if facts.other_run or facts.working or facts.rework or facts.unfinished or facts.full:
        return "", ""
    checks = ci_state(health["checks"])
    if health["mergeable"] == "UNKNOWN" or checks == "pending":
        return "", ""
    # A conflict fix merges the base in. Restack is about to move a stacked branch instead, so its checks are likely stale too.
    if facts.stacked and health["mergeable"] == "CONFLICTING":
        return "", ""
    # A conflict goes first, as CI may not run on a PR that has one.
    issue = "conflict" if health["mergeable"] == "CONFLICTING" else "ci" if checks == "failed" else ""
    if not issue or entry["tried"].get(issue) == health["head"]:
        return "", ""
    if len(entry["pushes"].get(issue, [])) >= PUSHES:
        return "spent", issue
    return issue, ""
