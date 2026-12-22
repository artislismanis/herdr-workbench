"""Reminders about what waits on you, as one notification is easy to miss. Run from the sample timer, so it reads local files only."""

from collections.abc import Callable
from datetime import datetime

from .boardview import WORK, Standing, Waiting, Work, heading, working
from .review import decisions
from .store import FOCUS, Store, stamp
from .throttle import in_hours

REMINDED = "reminded.json"
AFTER = 3600  # working seconds before the first reminder
NOTICED = "noticed.json"
NOTICE_AFTER = 1800  # seconds by the clock, as runs also stop out of working hours
UNSEEN = "out of hours"  # no day, so the first working look still reminds, as nobody was there for the notice


def notice(store: Store, standing: Standing, now: float, notify: Callable[[str, str], None], work: Work = WORK) -> dict[str, str]:
    """One notification for each stop that has waited on you half an hour, at any hour. Gives the rows that had theirs, as `remind` keys them, each with the day that counts as reminded."""
    stops = {}
    for e in store.history():
        if e["type"] in ("parked", "waiting"):
            key = f"{e['repo']}/{e['key']}"
            stops[key] = (stops.get(key, (0, ""))[0] + 1, e["at"])
    seen = store.read(NOTICED)
    kept, rows, due = {}, {}, []
    for run in (r for r in store.all() if r.status in ("parked", "waiting")):
        key = f"{run.repo}/{run.key}"
        if key in stops and seen.get(key, [])[:2] == list(stops[key]):
            kept[key] = seen[key]  # snoozed or not, so waking it sends no second one
    for row, run in ((row, run) for row in standing.asks() for run in row.people):
        if run.status not in ("parked", "waiting") or heading(run) != "Needs you" or (key := f"{run.repo}/{run.key}") not in stops:
            continue
        if key not in kept:
            if now - stamp(stops[key][1]) < NOTICE_AFTER:
                continue
            kept[key] = [*stops[key], now]
            due.append((row.ref, run))
        if run is row.run:  # the reminder is for the row, under the run it names
            sent = datetime.fromtimestamp(kept[key][2])
            rows["|".join(row.ref)] = sent.date().isoformat() if in_hours(sent, work) else UNSEEN
    store.write(NOTICED, kept)  # first, so a notification that fails isn't sent every 5 minutes
    for ref, run in due:
        store.write(FOCUS, {"ref": list(ref), "at": now})
        asks = " ".join(one["Ask"] for one in decisions(run.reason)[1] if "Ask" in one)
        notify(f"{run.key} is waiting on you", asks or run.reason)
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
