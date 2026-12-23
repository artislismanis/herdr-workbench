"""CI on a base after workshop merges into it, and whether a PR behind its base can merge as it is: docs/how-to/deploy.md, "Checks against the base"."""

from functools import cache
from typing import Any

from .engine import STOPS, Engine
from .engine_base import BASES, CI_MINUTES, CI_SETTLE, unfinished
from .tools import BASE_RED, owner_repo

LAG = 600  # seconds a merge's files still count, as GitHub's compare can be late to show them
RAN = ("SUCCESS", "NEUTRAL")  # docs/how-to/deploy.md, "Checks against the base": a skipped check lifts no stop


def base_of(engine: Engine, url: str, branch: str, usual: str) -> str:
    """The branch the merge lands on. A PR in a stack takes those below it along, onto the bottom one's base."""
    return engine.tools.stack_base(url) if branch != usual and engine.tools.in_stack(url) is True else branch


def record(engine: Engine, repo: str, url: str, branch: str, files: list[str] | None) -> None:
    """Notes a merge workshop made. It never raises, as the PR has merged whatever happens here."""
    entry = {"repo": repo, "slug": "/".join(url.split("/")[-4:-2]), "branch": branch, "commit": "", "files": files, "at": engine.clock(), "red": [], "done": False}
    try:
        entry["commit"] = merge_commit(engine, url)
    except STOPS as failed:  # the next look reads it again
        print(f"base: reading the merge commit of {url}: {failed}")
    engine.store.write(BASES, engine.store.read(BASES) | {url: entry})


def merge_commit(engine: Engine, url: str) -> str:
    return (engine.tools.pr_state(url).get("mergeCommit") or {}).get("oid", "")


def look(engine: Engine, on: tuple[str, str] | None = None) -> None:
    """Reads the CI of each merge that hasn't finished or is red, all of them or those into one (slug, branch)."""
    records = engine.store.read(BASES)
    before = repr(records)
    for url, entry in list(records.items()):
        if on and (entry["slug"], entry["branch"]) != on:
            continue
        try:
            look_at(engine, records, url, entry)
            entry.pop("unread", None)
        except STOPS as failed:  # merge() passes on, so nothing merges on a read that failed
            if on:
                raise
            if not entry.get("unread"):  # once, as each tick would log it again
                engine.store.note(entry["repo"], "merge", "check_failed", reason=f"reading CI after {url}: {failed}")
                entry["unread"] = True
    now = engine.clock()
    records = {url: e for url, e in records.items() if e["red"] or not e["done"] or now - e["at"] < LAG}
    if repr(records) != before:
        engine.store.write(BASES, records)


def look_at(engine: Engine, records: dict[str, Any], url: str, entry: dict[str, Any]) -> None:
    """Changes the entry only once every read for it has answered, so a failed read loses no notice."""
    age, slug, done = engine.clock() - entry["at"], entry["slug"], entry["done"]
    if done and not entry["red"]:
        return
    over = age >= CI_MINUTES * 60
    entry["commit"] = entry["commit"] or merge_commit(engine, url)
    checks = engine.tools.commit_checks(slug, entry["commit"]) if entry["commit"] else []
    own = [c for c in checks if c["name"] not in entry.get("lifted", [])]
    stopped = entry["red"]
    if gone := set(stopped) - {c["name"] for c in own if c["state"] in (*RAN, *BASE_RED) or unfinished([c])}:
        # A stop can name a job that's left out of the checks. Absence alone lifts nothing, so ask which were.
        ignored = gone & engine.tools.ignored_checks(slug, entry["commit"])
        stopped = [name for name in stopped if name not in ignored]
    red = sorted({*stopped, *(c["name"] for c in own if c["state"] in BASE_RED)})
    if red:
        if lifts(own, red):
            entry["red"], entry["done"] = [], over
            return
        if stopped and red != stopped:
            entry["red"] = red  # before the tip read, which can fail
            note_red(engine, url, entry, red)
            engine.store.write(BASES, records)  # first, so it's noted once
        elif stopped:
            entry["red"] = stopped
        tip = engine.tools.commit_sha(slug, entry["branch"])
        if tip != entry["commit"] and lifts(engine.tools.commit_checks(slug, tip), red):
            lift(entry, red)
            return
        if not stopped:
            entry["red"], entry["done"], entry["red_at"] = red, True, engine.clock()
            note_red(engine, url, entry, red)
            engine.store.write(BASES, records)  # first, so you're told once
            engine.tools.notify(f"Workshop: {entry['branch']} is red after #{url.rsplit('/', 1)[-1]}", f"{', '.join(red)} failed on the merge commit: {url}")
        return
    entry["red"] = []
    entry["done"] = over and not unfinished(own)  # GitHub lists some checks late, so a short list is not all of them
    if age >= CI_SETTLE:
        for other in records.values():
            older = (other["slug"], other["branch"]) == (slug, entry["branch"]) and other["at"] < entry["at"]
            if older and other["red"] and lifts(checks, other["red"]):
                lift(other, other["red"])


def lift(entry: dict[str, Any], names: list[str]) -> None:
    """Lifts the stop for these checks alone, so one that fails on the commit later stops merges again."""
    entry["lifted"] = [*entry.get("lifted", []), *names]
    entry["red"], entry["done"] = [], False


def note_red(engine: Engine, url: str, entry: dict[str, Any], red: list[str]) -> None:
    engine.store.note(entry["repo"], "merge", "base_red", pr=url, commit=entry["commit"], checks=red)


def lifts(checks: list[dict[str, str]], names: list[str]) -> bool:
    """Whether each named check ran and passed, with no other failed or still running."""
    ran = {c["name"] for c in checks if c["state"] in RAN}
    return set(names) <= ran and not unfinished(checks) and not any(c["state"] in BASE_RED for c in checks)


def holds(engine: Engine, url: str, commit: str, head: str) -> bool:
    return bool(commit) and engine.tools.behind(url, commit, head) == 0


def unread_before(engine: Engine, url: str, branch: str, at: float) -> bool:
    """Whether a recent merge into the branch, made by then, still has no merge commit read."""
    return any((e["slug"], e["branch"]) == (owner_repo(url), branch) and not e["commit"] and e["at"] <= at and engine.clock() - e["at"] < LAG for e in engine.store.read(BASES).values())


def refusal(engine: Engine, url: str, pr: dict[str, Any], head: str, usual: str, checks: list[dict[str, str]] | None) -> str:
    """Why a red base stops this merge, or nothing. checks are those of head, or None while they run, as holding the red commit is then enough to wait."""
    slug = "/".join(url.split("/")[-4:-2])
    if not any(e["slug"] == slug for e in engine.store.read(BASES).values()):
        return ""
    branch = base_of(engine, url, pr.get("baseRefName") or engine.tools.against_base(url, head)["branch"], usual)
    look(engine, (slug, branch))
    reds = [(u, e) for u, e in engine.store.read(BASES).items() if (e["slug"], e["branch"]) == (slug, branch) and e["red"]]
    if not (stops := [(u, e) for u, e in reds if not (holds(engine, url, e["commit"], head) and (checks is None or lifts(checks, e["red"])))]):
        return ""
    last, entry = max(stops, key=lambda found: found[1]["at"])
    return f"{url} isn't merged: CI on {branch} is red after {last}, as {', '.join(entry['red'])} failed. Rerun it there, or merge a fix whose branch has that commit and passed the failed check. For a check that runs on {branch} alone, rerun it there or merge on GitHub."


def catch_up(engine: Engine, repo: str, url: str, head: str, checks: list[dict[str, str]], gap: dict[str, Any]) -> dict[str, Any] | None:
    """The gap to bring the PR up to date across, or None where it merges as it is. Anything unsure brings it up to date."""
    mine = gap.get("files")
    required = cache(lambda: engine.tools.required_checks(url, gap["branch"]))
    tested = cache(lambda: engine.tools.tested_base(url, head, checks, required()))
    try:
        if gap["behind"]:
            theirs = gap.get("theirs")
            if mine is None or theirs is None or not checks or gap["mergeable"] == "CONFLICTING":
                return gap
            if set(mine) & set(theirs):
                since = engine.tools.files_between(url, tested(), gap["base"]) if tested() else None
                if since is None or set(mine) & set(since):
                    return gap
            if engine.tools.strict(url, gap["branch"]) or engine.tools.in_stack(url):
                return gap
            if set(required()) - {c["name"] for c in checks}:
                return gap
        slug = "/".join(url.split("/")[-4:-2])
        for entry in engine.store.read(BASES).values():
            recent = (entry["slug"], entry["branch"]) == (slug, gap["branch"]) and engine.clock() - entry["at"] < LAG
            unknown = recent and (mine is None or entry["files"] is None)
            if recent and (unknown or set(mine or []) & set(entry["files"] or [])) and not holds(engine, url, entry["commit"], head):
                if gap["behind"] and tested() and holds(engine, url, entry["commit"], tested()):
                    continue
                return gap | {"base": entry["commit"] or gap["base"]}
    except STOPS as failed:
        engine.store.note(repo, "merge", "check_failed", reason=f"weighing whether {url} needs {gap['branch']}: {failed}")
        return gap
    return None
