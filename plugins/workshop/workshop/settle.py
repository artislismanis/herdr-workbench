"""What has settled and what you put aside, kept in two small files in the state folder. The board, the sample and the commands that list your pile read them, and none makes an API call."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .store import Store, read_state
from .throttle import DAYS, Hours

SETTLED = "settled.json"  # "repo/key" of a run, to when it settled
SNOOZED = "snoozed.json"  # a run's "repo/key" or a PR's url, to {"until": when it wakes, "change": what it wakes on}
HOUR = 3600


@dataclass
class Hold:
    settled: dict[str, float] = field(default_factory=dict)
    snoozed: dict[str, dict[str, Any]] = field(default_factory=dict)


def load(store: Store) -> Hold:
    return Hold(read_state(store, SETTLED), read_state(store, SNOOZED))


def asleep(entry: dict[str, Any], change: str, now: float) -> bool:
    """A snooze to a time holds until then. One until it changes holds while what it was taken on stays the same."""
    return now < entry["until"] if entry.get("until") else entry.get("change", "") == change


def keep_settled(store: Store, found: dict[str, float]) -> None:
    """Written once, so the first time anyone saw it settle is the time it keeps."""
    seen = store.read(SETTLED)
    if new := {key: at for key, at in found.items() if key not in seen}:
        store.write(SETTLED, {**seen, **new})


def put_aside(store: Store, key: str, until: float, change: str) -> None:
    store.write(SNOOZED, {**store.read(SNOOZED), key: {"until": until, "change": change}})


def wake(store: Store, keys: set[str]) -> None:
    held = store.read(SNOOZED)
    if keys & held.keys():
        store.write(SNOOZED, {key: entry for key, entry in held.items() if key not in keys})


def forget(store: Store, lapsed: set[str], woke: set[str]) -> None:
    """Drops a settle whose run moved on, and a snooze that has ended."""
    seen = store.read(SETTLED)
    if lapsed & seen.keys():
        store.write(SETTLED, {key: at for key, at in seen.items() if key not in lapsed})
    wake(store, woke)


def next_start(now: float, hours: Hours) -> float:
    """The start of your next working day: the first start of hours that's still to come, within a week."""
    moment = datetime.fromtimestamp(now)
    for ahead in range(8):
        day = moment + timedelta(days=ahead)
        if (span := hours.get(DAYS[day.weekday()])) and (start := day.replace(hour=span[0], minute=0, second=0, microsecond=0)).timestamp() > now:
            return start.timestamp()
    return now + 24 * HOUR
