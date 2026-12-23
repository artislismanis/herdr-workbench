"""A step that keeps sending the work back gets a design note asked of the builder: design_note.md."""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..engine_finding_tests import REPORT as FINDING_TESTS_REPORT
from ..events import ID, NAME, Event, Field
from ..pipeline import blocks
from ..review import findings
from ..shadow import claims
from ..store import Run

NOTE = "design-note.md"
ROUNDS = 2
KIND = re.compile(r"^KIND:[ \t]*(?:one|several)\b", re.MULTILINE)
RULE = re.compile(r"^RULE:[ \t]*\S", re.MULTILINE)
SHAPE = "a line `KIND: one` or `KIND: several`, and a line `RULE:` with the single rule. Where the faults are of several kinds, `RULE:` says why no one rule ends them"


def check_settings(table: Any) -> str:
    rounds = table.get("rounds", ROUNDS) if isinstance(table, Mapping) else None
    return "" if type(rounds) is int and rounds >= 1 else "[design_note] rounds must be a whole number, 1 or more"


def sent_back(engine: Any, run: Run, step: dict[str, Any], target: dict[str, Any], verdict: str) -> None:
    run.note = {}
    if verdict == "REJECTED" or target["kind"] != "agent" or target.get("read_only") or step["id"] not in [s["id"] for s in run.pipeline["steps"]]:
        return
    by = step["id"]
    run.send_backs[by] = count = run.send_backs.get(by, 0) + 1
    if count < engine.note_rounds:
        return
    report = engine._report(run, step)
    found = findings(report.read_text(encoding="utf-8", errors="replace")) if report.exists() else None
    blocking = [one for one in found or [] if one["kind"] == "blocking"]
    if len(run.senders) < 2 and len(blocking) == 1 and "small" in blocking[0]:  # a second sender has a finding too
        return
    engine._keep_earlier(engine.store.files(run) / NOTE)  # now, so an old note never passes for this round's
    run.note = {"step": target["id"], "by": by, "round": count}


def _owed(run: Run, step: dict[str, Any]) -> bool:
    return run.note.get("step") == step["id"]


def _reports(engine: Any, run: Run, by: str) -> list[Path]:
    from ..boardview import latest_name  # it imports the engine, which loads this file

    sender = run.pipeline["steps"][run.index_of(by)]
    names = {engine._report(run, sender).name} | ({FINDING_TESTS_REPORT} if sender["kind"] in ("command", "proof") else set())
    return sorted((path for path in engine.store.files(run).glob("*") if latest_name(path.name) in names and path.stat().st_mtime_ns not in run.old_reports), key=lambda path: path.stat().st_mtime_ns)


def prompt_added(engine: Any, run: Run, step: dict[str, Any]) -> str:
    if not _owed(run, step):
        return ""
    run.note.pop("told", None)
    by = run.note["by"]
    reports = ", ".join(f"`{path}`" for path in _reports(engine, run, by)) or f"those in `{engine.store.files(run)}`"
    return (
        f"## Design note first\n\n`{by}` has sent this work back {run.note['round']} times. Before you change anything, read every report it wrote in this run: {reports}. "
        f"Then write `{engine.store.files(run) / NOTE}` with {SHAPE}.\n\n"
        "Build that rule. Don't patch the cases one by one. This wins over \"Fix what it found, nothing else\", but not over the ticket or an `**Invariant:**` of the plan."
    )


def _written(engine: Any, run: Run) -> str:
    path = engine.store.files(run) / NOTE
    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    return text.strip() if KIND.search(text) and RULE.search(text) else ""


def turn_ended(engine: Any, run: Run, step: dict[str, Any]) -> str:
    """What to tell an agent that ended its round with no usable note. It's told once."""
    if not _owed(run, step) or run.note.get("told") or _written(engine, run):
        return ""
    run.note["told"] = True
    return f"`{engine.store.files(run) / NOTE}` is missing, or lacks a `KIND:` or `RULE:` line. Write it now, with {SHAPE}. Check your change follows that rule, then write `{engine._report(run, step)}` again."


def step_finished(engine: Any, run: Run, step: dict[str, Any]) -> None:
    if not _owed(run, step):
        return
    if text := _written(engine, run):
        run.noted = {"by": run.note["by"], "round": run.note["round"], "text": text}
        engine.store.event(run, "design_note", step=step["id"], by=run.note["by"], round=run.note["round"])
    run.note = {}


def figures(events: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """The rounds after a second or later send-back, with a note and without, and how many the same step sent back again."""
    from ..engine_base import CAPPED  # it imports the features, as stats does
    from ..stats import _machine_send_backs

    reads = {name for name, step in blocks().items() if step.get("read_only") or step.get("kind") != "agent"}
    found = {side: {"rounds": 0, "sent_back_again": 0} for side in ("with_note", "without_note")}

    def close(one: dict[str, Any]) -> None:
        side = found["with_note" if one["noted"] else "without_note"]
        side["rounds"] += 1
        side["sent_back_again"] += one["again"]

    for attempts in claims(events).values():
        for attempt in attempts:
            count: dict[str, int] = {}
            latest: dict[str, dict[str, Any]] = {}
            for e in attempt:
                if e["type"] == "rework":
                    for one in latest.values():
                        close(one)
                    count, latest = {}, {}
                elif e["type"] == "design_note" and latest.get(e["by"], {}).get("round") == e["round"]:
                    latest[e["by"]]["noted"] = True
                elif e["type"] == "parked" and CAPPED.match(e["reason"]):  # the no at the cap logs no sent_back
                    if one := latest.pop(e["reason"].split()[0], None):
                        close(one | {"again": True})
                elif _machine_send_backs([e]) and e.get("step") not in reads:
                    by = e["by"]
                    if by in latest:
                        close(latest.pop(by) | {"again": True})
                    count[by] = count.get(by, 0) + 1
                    if count[by] >= 2:
                        latest[by] = {"round": count[by], "noted": False, "again": False}
            for one in latest.values():
                close(one)
    return found


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"design_note": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = figures(events)
    lines = [f"  {side.replace('_', ' a design ')}: {one['rounds']} rounds, {one['sent_back_again']} sent back again" for side, one in found.items()]
    return ["Rounds after a second or later send-back by one step:", *lines] if any(one["rounds"] for one in found.values()) else []


EVENTS = {
    "design_note": Event(
        "2026-12-23",
        "A round that built after repeated send-backs began with a design note. The note's text is never logged.",
        {"step": Field("the step that built", mark=ID), "by": Field("the step that sent the work back", mark=NAME), "round": Field("how many times `by` had sent it back")},
    )
}
