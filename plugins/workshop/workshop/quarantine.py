"""Which tickets have failed too often to be run again. Read from the events, as nothing else says where one run of a ticket ended and the next began."""

from typing import Any

from .reasons import FAILURE, of


def label_for(label: str) -> str:
    return f"{label}-quarantined"


def refusal(label: str) -> str:
    return f"quarantined after repeated failed runs: remove the {label_for(label)} label to run it again."


def _runs(events: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """One ticket's events, split where each run claimed it."""
    found: list[list[dict[str, Any]]] = []
    for event in events:
        if event["type"] == "claimed":
            found.append([])
        if found:
            found[-1].append(event)
    return found


def _outcome(run: list[dict[str, Any]]) -> tuple[str, str]:
    """How a run ended, and why if it failed. One you dropped, or one still going or waiting on you, is a skip. One your no at a gate stopped is rejected."""
    if any(e["type"] == "intervened" and e["what"] == "drop" for e in run):
        return "skip", ""
    if any(e["type"] == "finished" for e in run):
        return "success", ""
    stops = [e for e in run if e["type"] == "dropped" or e["type"] == "held" and of(e["reason"]).type == FAILURE]
    if not stops:
        return "skip", ""
    return ("rejected", "") if stops[-1].get("yours") else ("failed", stops[-1].get("detail", stops[-1]["reason"]))


def latest(history: list[dict[str, Any]], repo: str, key: str) -> str:
    runs = _runs([e for e in history if e["repo"] == repo and e["key"] == key])
    return _outcome(runs[-1])[0] if runs else "skip"


def outcomes(history: list[dict[str, Any]], repo: str, key: str) -> list[tuple[str, str]]:
    """Each run claimed since the ticket's last quarantine, oldest first. A released quarantine never happened, so it starts nothing again."""
    events = [e for e in history if e["repo"] == repo and e["key"] == key]
    marks = [-1]
    for index, event in enumerate(events):
        if event["type"] == "quarantined":
            marks.append(index)
        elif event["type"] == "released" and len(marks) > 1:
            marks.pop()
    # The run that was going at the quarantine claimed before it, so it's left out with those before it.
    return [_outcome(run) for run in _runs(events[marks[-1] + 1 :])]


def streak(found: list[tuple[str, str]]) -> list[str]:
    """Why each of the runs that failed in a row, up to the latest, did. A skipped or rejected run neither counts nor breaks the row."""
    reasons: list[str] = []
    for outcome, reason in reversed(found):
        if outcome == "success":
            break
        if outcome == "failed":
            reasons.append(reason)
    return reasons[::-1]


def standing(history: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """The quarantines not released, nor followed by another run, by repo and key."""
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for event in history:
        if event["type"] == "quarantined":
            found[(event["repo"], event["key"])] = event
        elif event["type"] in ("released", "claimed"):
            found.pop((event["repo"], event["key"]), None)
    return found
