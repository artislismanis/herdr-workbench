"""`workshop catch-up`: what happened since you last spoke in the Principal chat: catch_up.md."""

import json
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .. import saved_names, settle, transcripts
from ..backlog import SNAPSHOT
from ..boardview import DONE_HOURS, Standing, heading, name, stamp
from ..engine import Engine
from ..lead import suggestion
from ..said import said_by
from ..store import Run, read_state, run_from, utc
from ..tools import HANDED_ON, handover
from . import Command
from .asks import FOLLOW_ASK, dated
from .lead_wait import quoted

WITHOUT_A_MESSAGE = 24 * 60 * 60
SAME_ACT = 60  # seconds: catch_up.md, "Each act is one entry"
BY_LEAD, BY_RULE, BY_HAND, UNKNOWN = "Operator", "rule", "person or lead", "unknown"
LEAD_NOTE = "The Operator: "
NAMES_PR = ("finished", "landed_by_tick", "merged_early", "second_ai_review", "independent_reply")
FILED = {"file": "filed", "File it": "filed", "skip": "skipped", "Skip it": "skipped"}


@dataclass
class Open:
    """A retry or an answer that a later event of its run can still be part of."""

    entry: dict[str, str]
    among: list[dict[str, str]]  # the list that holds it
    takes: bool = False  # a `decided` makes it an answer
    by_hand: bool = False  # a command of yours began it, so it can stop again before its `decided`
    stopped: bool = False  # the run has stopped again since
    awaited: bool = False  # the Operator's or a rule's, whose `retried` is still to come


def ref_of(event: dict[str, Any]) -> str:
    return f"{event['repo']}/{event['key']}"


def near(began: str, event: dict[str, Any]) -> bool:
    return stamp(event["at"]) - stamp(began) < SAME_ACT


def logged(engine: Engine) -> list[dict[str, Any]]:
    """Each line of the log that can be read."""
    path = engine.store.root / "events.jsonl"
    found = map(saved_names.reader(path.name), transcripts.entries(path)) if path.exists() else ()
    return [e for e in found if all(isinstance(e.get(key), str) for key in ("type", "repo", "key")) and dated(e.get("at"))]


def runs_of(engine: Engine) -> list[Run]:
    found = []
    for path in sorted((engine.store.root / "runs").glob("*.json")):
        try:
            found.append(run_from(path.read_text(encoding="utf-8"), path))
        except (OSError, ValueError, TypeError, AttributeError) as failed:
            print(f"workshop: {path.name} can't be read, so it's left out: {failed}", file=sys.stderr)
    return found


def merges(events: list[dict[str, Any]], runs: list[Run]) -> list[dict[str, str]]:
    """Each merged PR once, at the first event of its merge, however many runs and the tick logged it."""
    prs = {name(run): run.pr for run in runs}
    known: dict[str, str] = {}  # by run, the PR the log itself gave, which outlasts its run file
    found: dict[str, dict[str, str]] = {}
    for event in events:
        ref, kind = ref_of(event), event["type"]
        if kind in NAMES_PR and event.get("pr"):
            known[ref] = str(event["pr"])
        if kind not in ("merged", "landed_by_tick", "merged_early") and not (kind == "landed" and event.get("state") == "merged"):
            continue
        pr = str(event.get("pr") or known.get(ref) or prs.get(ref, ""))
        one = found.setdefault(pr or ref, {"ref": ref, "at": event["at"], "pr": pr})
        if kind in ("merged", "landed_by_tick"):  # the delivery's, where a helper run's end was logged first
            one["ref"] = ref
    return list(found.values())


def retries_and_answers(events: list[dict[str, Any]]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Each retry and each answer once: "Each act is one entry" in catch_up.md."""
    retried: list[dict[str, str]] = []
    answered: list[dict[str, str]] = []
    opened: dict[str, Open] = {}
    by_hand: set[str] = set()  # your command is under way
    covered: dict[str, str] = {}  # when its `decided` was logged, as an `answered` right after is workshop carrying it out

    def retry(event: dict[str, Any], by: str, why: str, **marks: bool) -> None:
        entry = {"ref": ref_of(event), "at": event["at"], "by": by, "why": why}
        retried.append(entry)
        opened[entry["ref"]] = Open(entry, retried, **marks)

    def answer(event: dict[str, Any], via: str, choice: str = "", ask: str = "", **marks: bool) -> None:
        entry = {"ref": ref_of(event), "at": event["at"], "ask": ask, "choice": choice, "via": via}
        answered.append(entry)
        opened[entry["ref"]] = Open(entry, answered, **marks)

    for event in events:
        ref, kind, note = ref_of(event), event.get("held_as", event["type"]), str(event.get("note") or "")
        if ref in opened and not near(opened[ref].entry["at"], event):
            del opened[ref]
        one = opened.get(ref)
        if kind in ("intervened", "stop", "wait"):
            covered.pop(ref, None)
            if kind == "intervened":
                by_hand.add(ref)
                opened.pop(ref, None)
            elif one:
                one.stopped = True
        elif kind == "guided" and event.get("comments"):
            answer(event, "work item comment")
        elif kind == "lead_answered":
            answer(event, BY_LEAD, choice=str(event.get("rule") or ""))
        elif kind == "rule_retried":  # its own entry, so it leaves an open act as it is
            retried.append({"ref": ref, "at": event["at"], "by": BY_RULE, "why": str(event.get("reason") or "")})
        elif kind == "lead_retried":
            retry(event, BY_LEAD, str(event.get("why") or ""), awaited=True)
        elif kind == "lead_acted" and event.get("act") == "resume":
            retry(event, BY_RULE, "", awaited=True)
        elif kind == "retried":
            if one and one.awaited and not one.stopped and (one.entry["by"] == BY_RULE or note.startswith(LEAD_NOTE)):
                one.awaited = False
                if one.entry["by"] == BY_RULE:
                    one.entry["why"] = note
            elif note.startswith(LEAD_NOTE):
                retry(event, BY_LEAD, note.removeprefix(LEAD_NOTE))
            else:
                retry(event, said_by(event.get("by"), BY_HAND).rstrip(",") or UNKNOWN, note, takes=True, by_hand=ref in by_hand)
        elif kind == "answered" and (not one or one.stopped) and not (ref in covered and near(covered[ref], event)):
            if event.get("where") == "pane":
                answer(event, "pane")
            else:
                answer(event, said_by(event.get("by"), "workshop").rstrip(",") or "workshop", takes=True, by_hand=ref in by_hand)
        elif kind == "decided":
            entry = {"ref": ref, "at": event["at"], "ask": str(event.get("ask") or ""), "choice": str(event.get("choice") or ""), "via": str(event.get("via") or "")}
            answered.append(entry)
            if entry["ask"].startswith(FOLLOW_ASK):  # logged under its work item, whose run it doesn't answer
                continue
            if one and one.takes and (one.by_hand or not one.stopped):
                one.among.remove(one.entry)
            opened.pop(ref, None)
            by_hand.discard(ref)
            covered[ref] = event["at"]
    return retried, answered


def stuck(engine: Engine, cfg: dict[str, Any], events: list[dict[str, Any]], runs: list[Run]) -> list[dict[str, str]]:
    """Each run stopped for you or waiting on a file hold now, whenever that began."""
    stops = {ref_of(event): event["at"] for event in events if event.get("held_as") in ("stop", "wait")}
    prs = read_state(engine.store, SNAPSHOT).get("prs", {}).get("items", [])
    settled = Standing(runs, prs, lambda run: False, events, engine.clock(), settle.load(engine.store), cfg.get("done_hours", DONE_HOURS), rows=False).settled
    found = []
    for run in runs:
        ref = name(run)
        if run.cleared or (run.repo, run.key) in settled:
            continue
        if run.on_hold:
            found.append({"ref": ref, "at": utc(run.held_since), "why": run.reason})
        elif heading(run) == "Needs you" and run.stands != "finished":  # a draft to your-review is delivered, not stuck
            why = run.reason or (f"waits for you to talk at {run.current['id'] if run.current else 'its step'}" if run.your_turn else "")
            stopped = run.stands in ("stop", "wait")  # a talk is no stop, so it has its own start and no suggestion
            at = stops.get(ref) if stopped else ""
            said = suggestion(engine, run, events) if stopped else ""
            found.append({"ref": ref, "at": at or utc(run.turn_at if run.your_turn else run.stopped_at), "why": why} | ({"suggest": said} if said else {}))
    return sorted(found, key=lambda one: one["at"])


def report(engine: Engine, cfg: dict[str, Any]) -> dict[str, Any]:
    spoke = transcripts.spoke_at(transcripts.transcripts(engine.store.root / "lead"), HANDED_ON.format(handover()))
    since = utc(spoke or engine.clock() - WITHOUT_A_MESSAGE)
    events, runs = logged(engine), runs_of(engine)
    retried, answered = retries_and_answers(events)
    new = {part: sorted((one for one in found if one["at"] >= since), key=lambda one: one["at"]) for part, found in (("merged", merges(events, runs)), ("retried", retried), ("answered", answered))}
    return {"since": since, "spoke": bool(spoke), **new, "stuck": stuck(engine, cfg, events, runs)}


def part(title: str, lines: list[str]) -> list[str]:
    return [f"{title}:", *(f"  {line}" for line in lines)] if lines else [f"{title}: none."]


def text_of(found: dict[str, Any]) -> str:
    """Everything an agent or a person wrote goes in quotes."""
    start = "your last message in the Principal chat" if found["spoke"] else "24 hours ago, as no message of yours was found in the Principal chat"
    drafts = Counter(FILED.get(one["choice"], "answered another way") for one in found["answered"] if one["ask"].startswith(FOLLOW_ASK))
    answers = [f"{one['ref']} at {one['at']} by {one['via']}" + (f": {quoted(one['ask'])} got {quoted(one['choice'])}" if one["ask"] else f": {quoted(one['choice'])}" if one["choice"] else "") for one in found["answered"] if not one["ask"].startswith(FOLLOW_ASK)]
    if drafts:
        answers.append(f"Follow-up work items: {', '.join(f'{count} {what}' for what, count in sorted(drafts.items()))}.")
    return "\n".join(
        [
            f"Since {found['since']}, {start}.",
            *part("Merged", [f"{one['ref']} at {one['at']}: {one['pr'] or 'its PR is unknown'}" for one in found["merged"]]),
            *part("Retried", [f"{one['ref']} at {one['at']} by {one['by']}: {quoted(one['why'])}" for one in found["retried"]]),
            *part("Answered", answers),
            *part("Still stuck", [f"{one['ref']} since {one['at']}: {quoted(one['why'])}" + (f" Operator: {quoted(one['suggest'])}" if "suggest" in one else "") for one in found["stuck"]]),
        ]
    )


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    found = report(engine, cfg)
    print(json.dumps(found, indent=2) if argv[-1] == "--json" else text_of(found))


COMMANDS = {"catch-up": Command("catch-up [--json]", 0, command, reads=True, json=True)}
