"""Logs the first time two live builds of one repo change the same code: overlap_log.md."""

import time
from itertools import combinations
from pathlib import Path
from typing import Any

from .. import pack
from ..engine_base import all_shared, bare, delivers, never_held, stack_of
from ..events import ID, NUMBER, Event, Field
from ..shell import ToolError
from ..store import Run, Store, stamp
from .plan_check import changed

Build = tuple[str, str, float]  # repo, key and when it began, so a restart is a new build


def build(run: Run) -> Build:
    return run.repo, run.key, run.begun


def live(store: Store) -> list[Run]:
    return [r for r in sorted(store.all(), key=lambda r: (r.repo, r.key)) if delivers(r) and r.worktree and not (r.pr or r.merged_by or r.outcome or r.stands == "finished")]


def logged(events: list[dict[str, Any]]) -> set[frozenset[Build]]:
    return {frozenset((e["repo"], key, begun) for key, begun in zip((e["key"], e["other"]), e["builds"])) for e in events if e["type"] == "overlap_found"}


def parts_of(engine: Any, run: Run) -> list[str]:
    """What the build has changed so far, open edits and new files too. A Python file that doesn't parse is left for a later look."""
    work = Path(run.worktree)
    if not engine.tools.checked_out(work, run.branch):
        raise ToolError(f"the checkout isn't on {run.branch}")
    if engine.tools.merging(work):
        return []
    tree = engine.tools.proof_snapshot(work)
    sat = [engine.tools.fork_point(work, layer.base) for layer in (run, *engine.store.stacked_on(run))]
    if run.below_head and engine.tools.contains(work, run.below_head):
        sat.append(run.below_head)
    counted = [set(changed(work, run.base, tree=tree, since=commit)) for commit in dict.fromkeys(sat)]
    found = sorted(part for part in set().union(*counted) if all(part in parts or bare(part) in parts for parts in counted))  # overlap_log.md, "Whose changes count"
    python = pack.Tree(work, tree, (), time.monotonic() + pack.SECONDS).python(bare(part) for part in found if bare(part).lower().endswith(".py"))
    return [part for part in found if python.get(bare(part), True) is not None]


def both_change(ours: list[str], theirs: list[str], never: list[str]) -> list[str]:
    """The parts the file hold would hold either of the two on."""
    held = {path for a, b in ((ours, theirs), (theirs, ours)) for path, free in all_shared(a, b).items() if not free}
    return sorted(path for path in held if not never_held(path, never))


def consult(engine: Any, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """The git reads, which run outside the lock."""
    runs, done = live(engine.store), logged(engine.store.history())
    read: dict[Build, list[str] | None] = {}
    overlaps, failed = [], {}

    def parts(run: Run) -> list[str] | None:
        if build(run) not in read:
            try:
                read[build(run)] = parts_of(engine, run)
            except Exception as why:  # `ast` raises MemoryError on a long enough file
                read[build(run)], failed[run.repo, run.key] = None, f"overlap log: {why!r}"
        return read[build(run)]

    for a, b in combinations(runs, 2):
        if a.repo != b.repo or frozenset((build(a), build(b))) in done or b.key in stack_of(engine.store, a, [r for r in runs if r.repo == a.repo]):
            continue
        if (ours := parts(a)) and (theirs := parts(b)) and (same := both_change(ours, theirs, engine.never_holds_for(a))):
            overlaps.append((build(a), build(b), same))
    return {"overlaps": overlaps, "failed": failed} if overlaps or failed else None


def settle(engine: Any, found: dict[str, Any]) -> None:
    """Logs what still stands, as a run can open its PR or restart during the look."""
    runs, events = {build(r): r for r in live(engine.store)}, engine.store.history()
    done = logged(events)
    for first, second, parts in found["overlaps"]:
        if first not in runs or second not in runs or frozenset((first, second)) in done:
            continue
        a, b = runs[first], runs[second]
        engine.store.event(a, "overlap_found", other=b.key, parts=parts, step=a.current["id"] if a.current else "", other_step=b.current["id"] if b.current else "", builds=[a.begun, b.begun])
    for (repo, key), why in found["failed"].items():
        if not any(e["type"] == "check_failed" and (e["repo"], e["key"], e["reason"]) == (repo, key, why) for e in events):
            engine.store.note(repo, key, "check_failed", reason=why)


def overlaps(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each overlap, with the seconds from its sighting to the first PR of either build, or None with no PR."""
    found = []
    for at, seen in enumerate(events):
        if seen["type"] != "overlap_found":
            continue
        keys, lead = {seen["key"], seen["other"]}, None
        for later in events[at + 1 :]:
            if later["repo"] != seen["repo"] or later["key"] not in keys:
                continue
            if later["type"] == "claimed":  # a new build, whose PR says nothing of this one
                keys.discard(later["key"])
            elif later["type"] == "step" and later.get("pr"):
                lead = stamp(later["at"]) - stamp(seen["at"])
                break
        found.append({"repo": seen["repo"], "runs": [seen["key"], seen["other"]], "parts": seen["parts"], "seen": seen["at"], "lead_seconds": lead})
    return found


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    found = overlaps(events)
    return {"overlaps": {"total": len(found), "found": found}}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    from ..stats import _long  # stats.py loads the feature files

    if not (found := overlaps(events)):
        return []
    lines = [f"Overlaps between live builds: {len(found)}"]
    for one in found:
        lead = one["lead_seconds"]
        when = "no PR yet" if lead is None else f"seen {_long(lead)} before the first PR"
        lines.append(f"  {one['repo']} {' and '.join(one['runs'])}, {', '.join(one['parts'])}: {when}")
    return lines


EVENTS = {
    "overlap_found": Event(
        "2026-12-25",
        "Two live builds of one repo were first seen to change the same code. Logged once for each pair, on the run whose key sorts first.",
        {
            "other": Field("the key of the other run", mark=ID),
            "parts": Field("the parts both had changed at that look, each `path#name` or a bare path"),
            "step": Field("the step the run was at, empty where it was past its last", mark=ID),
            "other_step": Field("the same for the other run", mark=ID),
            "builds": Field("when each of the two builds began, in epoch seconds, this run first", mark=NUMBER),
        },
    )
}
