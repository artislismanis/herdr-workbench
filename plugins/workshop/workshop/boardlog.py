"""What you do on the board, written to the event log as it happens. Kinds, times, counts and choices only: never the text of a card, an option or an answer. Docs: docs/reference/board.md."""

from collections import defaultdict
from collections.abc import Callable
from typing import Any

from .reasons import WORKING, of
from .store import Run, Store
from .usage import spent_at


def stop_event(event: dict[str, Any]) -> bool:
    """A stop that waits on you, or the end of a run. A usage limit or a LATER keeps a run working, so it's no stop."""
    return event["type"] == "finished" or event["type"] == "held" and of(event["reason"]).type != WORKING


def stopped_at(events: list[dict[str, Any]]) -> tuple[str, float | None]:
    """When the run last stopped, as logged and in seconds. Empty where no stop was logged."""
    last = next((e for e in reversed(events) if stop_event(e)), None)
    return (last["at"], spent_at(last)) if last else ("", None)


class Record:
    def __init__(self, store: Store, clock: Callable[[], float]) -> None:
        self.store, self.clock, self.started = store, clock, clock()
        self.first = False
        self.visited: set[str] = set()
        self.listed: set[tuple[str, str, str]] = set()  # the asks already shown, by run and stop
        self.opens: dict[tuple[str, str], list[tuple[float, str]]] = defaultdict(list)
        self.card = 0.0  # when the open card opened

    def begin(self) -> None:
        self.store.note("workshop", "board", "board_session", what="opened")

    def acted(self) -> None:
        if not self.first:
            self.first = True
            self.store.note("workshop", "board", "board_session", what="acted", seconds=round(self.clock() - self.started, 1))

    def tab(self, name: str) -> None:
        if name not in self.visited:
            self.visited.add(name)
            self.store.note("workshop", "board", "board_session", what="tab", tab=name)

    def shown(self, run: Run, events: list[dict[str, Any]]) -> None:
        if (seen := (run.repo, run.key, stopped_at(events)[0])) not in self.listed:
            self.listed.add(seen)
            self.store.note(run.repo, run.key, "board_ask", what="shown")

    def peeked(self, run: Run) -> None:
        self.store.note(run.repo, run.key, "board_ask", what="peeked")

    def snoozed(self, run: Run) -> None:
        self.store.note(run.repo, run.key, "board_ask", what="snoozed")

    def opened(self, run: Run | None, kind: str) -> None:
        if run:
            self.opens[(run.repo, run.key)].append((self.clock(), kind))

    def answered(self, run: Run, events: list[dict[str, Any]], chose: str, options: int) -> None:
        """Opens since the stop count once: a series of cards for one run shares them, so the first card takes them."""
        now, stop = self.clock(), stopped_at(events)[1]
        opens = [kind for at, kind in self.opens.pop((run.repo, run.key), []) if stop is None or at >= stop]
        waited = None if stop is None else round(now - stop, 1)
        self.store.note(run.repo, run.key, "board_ask", what="answered", took=round(now - self.card, 1), waited=waited, chose=chose, options=options, reports=opens.count("reports"), diffs=opens.count("diffs"), tickets=opens.count("tickets"))
