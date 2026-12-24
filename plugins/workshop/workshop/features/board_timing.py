"""How long the board takes for a key, a read and a draw, logged once an hour for each tab: board_timing.md."""

import math
from collections import Counter, deque
from collections.abc import Callable
from statistics import median

from ..events import NAME, NUMBER, Event, Field
from ..store import Store

HOUR = 3600
KINDS = ("keys", "reads", "draws")
KEPT = 10_000  # the latest times of one kind on one tab, so a long run of held keys can't grow without end. The count goes on past it


def _figures(kind: str, said: str) -> dict[str, Field]:
    return {
        kind: Field(f"how many {said} were timed", mark=NUMBER),
        f"{kind}_ms": Field(f"the median time of the {said} in milliseconds, null with none", mark=NUMBER),
        f"{kind}_slow_ms": Field(f"the time that only one in twenty of the {said} passed, in milliseconds, null with none", mark=NUMBER),
    }


EVENTS = {
    "board_timing": Event(
        "2026-12-24",
        "How long the board took on one tab since it last logged, about an hour. It is logged under `workshop` and `board`, and holds no text.",
        {
            "tab": Field("the tab's name", mark=NAME),
            "runs": Field("the runs the board held", mark=NUMBER),
            "events": Field("the events the board held", mark=NUMBER),
            **_figures("keys", "keys and clicks"),
            **_figures("reads", "reads of changed files"),
            **_figures("draws", "draws"),
        },
    )
}


class Timing:
    def __init__(self, store: Store, clock: Callable[[], float]) -> None:
        self.store, self.clock, self.since = store, clock, clock()
        self.times: dict[tuple[str, str], deque[float]] = {}
        self.counts = Counter[tuple[str, str]]()

    def took(self, tab: str, kind: str, seconds: float) -> None:
        self.counts[tab, kind] += 1
        self.times.setdefault((tab, kind), deque(maxlen=KEPT)).append(seconds * 1000)

    def _figure(self, tab: str, kind: str) -> tuple[int, float | None, float | None]:
        """The count, the median and the slowest in twenty."""
        found = sorted(self.times.get((tab, kind), ()))
        if not found:
            return 0, None, None
        return self.counts[tab, kind], round(median(found), 1), round(found[math.ceil(len(found) * 19 / 20) - 1], 1)

    def hourly(self, runs: int, events: int) -> str:
        """An hour after the last go, logs each tab that has times and starts it afresh. Says why where a write failed, and keeps the rest for the next hour."""
        now = self.clock()
        self.since = min(self.since, now)  # a clock moved back doesn't put the next go off
        if now - self.since < HOUR:
            return ""
        self.since = now
        for tab in dict.fromkeys(tab for tab, _ in self.counts):
            (keys, keys_ms, keys_slow_ms), (reads, reads_ms, reads_slow_ms), (draws, draws_ms, draws_slow_ms) = (self._figure(tab, kind) for kind in KINDS)
            try:
                self.store.note("workshop", "board", "board_timing", tab=tab, runs=runs, events=events, keys=keys, keys_ms=keys_ms, keys_slow_ms=keys_slow_ms, reads=reads, reads_ms=reads_ms, reads_slow_ms=reads_slow_ms, draws=draws, draws_ms=draws_ms, draws_slow_ms=draws_slow_ms)
            except OSError as failed:
                return f"The board's times weren't logged: {failed}"
            for kind in KINDS:
                self.counts.pop((tab, kind), None)
                self.times.pop((tab, kind), None)
        return ""
