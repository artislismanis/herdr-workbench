"""Reminders about what waits on you, as one notification is easy to miss. Run from the sample timer, so it reads local files only."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from .boardview import WORK, Standing, Waiting, Work, heading, working
from .engine_base import ON_BOARD, REFUSED
from .review import decisions
from .store import FOCUS, Run, Store, stamp
from .throttle import in_hours

REMINDED = "reminded.json"
AFTER = 3600  # working seconds before the first reminder
NOTICED = "noticed.json"
NOTICE_AFTER = 1800  # seconds by the clock, as runs also stop out of working hours
UNSEEN = "out of hours"  # no day, so the first working look still reminds, as nobody was there for the notice


def wait_of(run: Run, stops: dict[tuple[str, str, bool], tuple[int, str]]) -> tuple[list[Any], float] | None:
    """What marks this wait on you, and when it began. None where the run waits on no one, or its start was never logged."""
    if heading(run) != "Needs you":
        return None
    if run.status == "running":
        return ([run.current["id"], run.turn_at], run.turn_at) if run.current and run.turn_at else None
    found = stops.get((run.repo, run.key, run.status == "done"))
    return (list(found), max(stamp(found[1]), run.turn_at)) if found else None


def asked(run: Run) -> str:
    if run.status == "running":
        return f"Your turn on {run.current['id']}: g on the board goes there."
    if run.status == "done":
        return f"{run.pr} g on the board goes there, and prefix+shift+u there {'posts' if run.on_a_pr else 'finishes'} it."
    return " ".join(one["Ask"] for one in decisions(run.reason)[1] if "Ask" in one) or (ON_BOARD if REFUSED in run.reason else run.reason)


def notice(store: Store, standing: Standing, now: float, notify: Callable[[str, str], None], work: Work = WORK) -> dict[str, str]:
    """One notification for each wait on you that has lasted half an hour, at any hour. Gives the rows that had theirs, as `remind` keys them, each with the day that counts as reminded."""
    stops: dict[tuple[str, str, bool], tuple[int, str]] = {}
    for e in store.history():
        if e["type"] in ("parked", "waiting", "finished"):
            key = e["repo"], e["key"], e["type"] == "finished"
            stops[key] = (stops.get(key, (0, ""))[0] + 1, e["at"])
    seen = store.read(NOTICED)
    # Every run that hasn't landed keeps its mark, snoozed or running too, so none gets a second notice.
    kept = {key: seen[key] for run in store.all() if not run.landed and (key := f"{run.repo}/{run.key}") in seen}
    rows, due = {}, []
    for row, run in ((row, run) for row in standing.asks() for run in row.people):
        if not (wait := wait_of(run, stops)):
            continue
        mark, began = wait
        key = f"{run.repo}/{run.key}"
        if kept.get(key, [])[:2] != mark:
            if now - began < NOTICE_AFTER:
                continue
            kept[key] = [*mark, now]
            due.append((row.ref, run))
        if run is row.run:  # the reminder is for the row, under the run it names
            sent = datetime.fromtimestamp(kept[key][2])
            rows["|".join(row.ref)] = sent.date().isoformat() if in_hours(sent, work) else UNSEEN
    store.write(NOTICED, kept)  # first, so a notification that fails isn't sent every 5 minutes
    for ref, run in due:
        store.write(FOCUS, {"ref": list(ref), "at": now})
        notify(f"{run.key} is waiting on you", asked(run))
    return rows


def remind(store: Store, found: list[Waiting], now: float, notify: Callable[[str, str], None], work: Work = WORK, noticed: dict[str, str] | None = None) -> None:
    """Once when something has waited an hour, unless it had its notice in working hours, then once each working morning while it still waits. Everything due goes in one notification."""
    if not in_hours(datetime.fromtimestamp(now), work):
        return
    seen, today, due, kept = store.read(REMINDED), datetime.fromtimestamp(now).date().isoformat(), [], {}
    for item in found:
        key = "|".join(item.ref)
        day = seen.get(key, "") or (noticed or {}).get(key, "")
        if (not day and item.since and working(stamp(item.since), now, work) >= AFTER) or (day and day != today):
            due.append(item)
            day = today
        if day:
            kept[key] = day
    store.write(REMINDED, kept)  # what no longer waits drops out, so it's reminded afresh if it comes back
    if due:
        store.write(FOCUS, {"ref": list(due[0].ref), "at": now})
        notify(f"{len(due)} waiting on you", ", ".join(f"{item.name} {item.label}" for item in due))
