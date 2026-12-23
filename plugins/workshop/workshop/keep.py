"""What the watch on a delivered PR does next. It only decides, from what it's given, so each guard can be tested on its own."""

from dataclasses import dataclass
from typing import Any

from .engine import PUSHES, ci_state

WATCH_DAYS = 7
REPLIES = 3  # replies the watch starts for one thread before it's yours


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
    replying: bool = False  # a reply on the PR has drafts you haven't sent, or is still making them
    red_passed: bool = False  # the delivery's `ci` step passed this head with red checks, and no required one is red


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


def comment_ids(found: dict[str, Any]) -> list[int]:
    """Every comment on the PR, whoever's it is and wherever it is."""
    notes = [note for thread in found["reviewThreads"]["nodes"] for note in thread["comments"]["nodes"]]
    return [node["databaseId"] for node in [*found["reviews"]["nodes"], *found["comments"]["nodes"], *notes]]


def thread_of(found: dict[str, Any], comment: int | None) -> str:
    """The thread a draft reply answers: `pr` for the PR itself, else the thread's first comment. Empty if it's in none."""
    if comment is None:
        return "pr"
    for thread in found["reviewThreads"]["nodes"]:
        notes = thread["comments"]["nodes"]
        if any(note["databaseId"] == comment for note in notes):
            return str(notes[0]["databaseId"])
    return ""


def waiting(said: dict[str, Any], me: str, entry: dict[str, Any]) -> dict[str, list[int]]:
    """The trusted comments no reply has been started for, by thread. Yours never count, as workshop posts under your login."""
    seen, held = set(entry.get("seen", [])), entry.get("held", {})
    # An approval's words ask for nothing. The brief still shows them.
    on_pr = [*(review for review in said["reviews"] if review["state"] != "APPROVED"), *said["comments"]]
    found = {}
    for thread, notes in [("pr", on_pr), *((str(t["key"]), t["notes"]) for t in said["threads"])]:
        new = [note["databaseId"] for note in notes if note["databaseId"] not in seen and (note["author"] or {}).get("login") != me]
        if new and thread not in held:
            found[thread] = new
    return found


def decide(health: dict[str, Any], entry: dict[str, Any], facts: Facts, waiting: dict[str, list[int]] | None = None) -> tuple[str, str]:
    """`conflict` or `ci` to start that fix, `reply` to answer the waiting comments, `stop` to end the watch, with why, `spent` for an issue that's back after its last push, `held` for a thread that's had its replies, or nothing."""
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
    if not issue:
        # A reply waits for a PR with neither, as a fix can change what the comments are about.
        for thread in waiting or {}:
            if entry.get("tries", {}).get(thread, 0) >= REPLIES:
                return "held", thread
        return "reply" if waiting and not facts.replying else "", ""
    if entry["tried"].get(issue) == health["head"] or issue == "ci" and facts.red_passed:
        return "", ""
    if len(entry["pushes"].get(issue, [])) >= PUSHES:
        return "spent", issue
    return issue, ""
