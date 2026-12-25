"""The last 7 whole days beside the 7 before, as the rows of the questions page in Grafana: week_figures.md."""

import fcntl
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from math import isclose
from pathlib import Path
from statistics import median
from typing import Any

from ..boardview import Work
from ..engine import Engine
from ..events import NAME, NUMBER, Event, Field, ended_as
from ..launch import work_of
from ..outcomes import DAY
from ..share import NOT_A_WORK_ITEM
from ..stats import PR_RUN, _by, _causes, _machine_send_backs, _merges, _step_of, _stops, _work_item_of, _totals, _waits
from ..store import read_state
from ..usage import spent_at
from . import verdict

STATE, LOCK = "week-figures.json", "week-figures.lock"  # the state is the UTC day the last whole set was logged on
WEEK = 7 * DAY
LEAST = 10  # merged work items each week needs before a figure is judged
QUARTER = 0.25  # how much worse than the week before turns a figure amber
TOP = 3
WAITS = "waits on you"  # no step has a space in its id
WORSE, HELD, FEW, UNJUDGED = "worse", "not worse", "too few merges to judge", "not judged"
NO_MERGE = re.compile(rf"{NOT_A_WORK_ITEM.pattern}|rev-\d+|check-.+")  # runs that never have a merge of their own
EVENTS = {
    "week_figure": Event(
        "2026-12-25",
        "The first tick of a UTC day worked out one row of the questions page. All rows are logged together, under `workshop` and `week`.",
        {
            "question": Field("the panel: `finish`, `time`, `rework`, `stops` or `cost`", mark=NAME),
            "row": Field("its place in the panel, from 1", mark=NUMBER),
            "figure": Field("what it counts, which can be a step, a cause or a kind of stop, or `none` for a row with nothing to list", mark=NAME),
            "now": Field("the figure over the last 7 whole UTC days, null with no value", mark=NUMBER),
            "before": Field("the same over the 7 days before those", mark=NUMBER),
            "state": Field(f"`{WORSE}`, `{HELD}`, `{FEW}` or `{UNJUDGED}`", mark=NAME),
        },
    )
}


@dataclass
class Week:
    """The totals of 7 days, from the helpers behind `workshop stats`."""

    merged: int
    hours: float | None
    rounds: int
    unset: int  # send-backs with no cause
    unpriced: int
    paid: float  # on tries that merged
    lost: float  # on tries dropped with no merge
    minutes: dict[str, float]
    causes: dict[str, float]
    stops: dict[str, float]
    usd: dict[str, float]  # on tries that merged, by step

    def each(self, total: float) -> float | None:
        return total / self.merged if self.merged else None

    def share_lost(self) -> float | None:
        return 100 * self.lost / (self.paid + self.lost) if self.paid + self.lost else None


@dataclass
class Try:
    """One go at a work item: week_figures.md."""

    spent: list[dict[str, Any]] = field(default_factory=list)
    end: dict[str, Any] | None = None  # its merge, or else its drop or report
    built: bool = False  # claimed under the work item key, so a `prep-` drop says nothing of it
    analysis: bool = False  # it delivers no PR, so no drop loses it


def _tries(log: list[dict[str, Any]], before: float) -> list[Try]:
    """Each with its end as the whole log has it, and its rounds up to `before`."""
    found: dict[str, list[Try]] = {}
    for e in log:
        tries = found.setdefault(_work_item_of(e), [Try()])
        last, preparing = tries[-1], e["key"].startswith("prep-")
        if e["type"] == "claimed":
            if last.end:
                tries.append(last := Try())
            last.built = last.built or not preparing
        elif e["type"] == "profiled":
            last.analysis = e["cell"].startswith("analysis-")
        elif e["type"] == "spent" and spent_at(e) < before and not PR_RUN.fullmatch(e["key"]):  # `_merges` gives those to a merge by PR number
            last.spent.append(e)
        elif e["type"] == "merged" or not last.end and (ended_as(e) == "analysed" and not preparing or ended_as(e) == "dropped" and not (preparing and last.built)):
            last.end = e
    return [one for tries in found.values() for one in tries]


def _week(log: list[dict[str, Any]], end: float, claimed: dict[tuple[str, str], float], work: Work) -> Week:
    """The work of the 7 days up to `end`. A try that ended in them brings all its rounds logged before `end`."""
    past = [e for e in log if spent_at(e) < end]
    events = [e for e in past if spent_at(e) >= end - WEEK]
    merges = [m for m in _merges(past) if spent_at(m.event) >= end - WEEK]
    first = {(m.repo, m.key): m.at for m in reversed(merges)}
    hours = [(at - claimed[work_item]) / 3600 for work_item, at in first.items() if work_item in claimed]
    spent = [e for e in events if e["type"] == "spent"]
    causes = _causes(events)
    on_pr = {id(m.event): [e for e in m.spent if PR_RUN.fullmatch(e["key"])] for m in merges}
    ended = [one for one in _tries(log, end) if one.end and end - WEEK <= spent_at(one.end) < end]
    paid = [e for one in ended if one.end["type"] == "merged" for e in one.spent + on_pr[id(one.end)]]
    lost = [e for one in ended if ended_as(one.end) == "dropped" and not one.analysis and not NO_MERGE.fullmatch(one.end["key"]) for e in one.spent]
    return Week(
        merged=len(first),
        hours=median(hours) if hours else None,
        rounds=len(_machine_send_backs(events)),
        unset=sum(counts.get("unset", 0) for counts in causes.values()),
        unpriced=sum(e["usd"] is None for e in paid + lost),
        paid=_totals(paid)["usd"],
        lost=_totals(lost)["usd"],
        minutes={step: _totals(some)["minutes"] for step, some in _by(spent, _step_of).items()} | {WAITS: sum(waited for waited, _ in _waits(events, work)) / 60},
        causes={f"{source}: {cause}": n for source, counts in causes.items() for cause, n in counts.items() if cause != "unset"},
        stops=_stops(events),
        usd={step: _totals(some)["usd"] for step, some in _by(paid, _step_of).items()},
    )


def _rounded(found: float | None) -> float | None:
    return None if found is None else round(found, 4)


def _worse(now: float, before: float, fewer: bool) -> bool:
    """Whether it is a quarter worse, or more. Any rise from 0 is."""
    limit = before * (1 - QUARTER if fewer else 1 + QUARTER)
    past = now < limit if fewer else now > limit
    return now != before and (past or isclose(now, limit))


def rows(events: list[dict[str, Any]], now: float, work: Work) -> list[dict[str, Any]]:
    """Each panel has the same rows whatever the log holds, so a new set takes the place of a whole old one."""
    midnight = now // DAY * DAY
    claimed: dict[tuple[str, str], float] = {}
    for e in events:
        if e["type"] == "claimed":
            claimed.setdefault((e["repo"], e["key"]), spent_at(e))
    weeks = this, last = [_week(events, end, claimed, work) for end in (midnight, midnight - WEEK)]
    few = min(this.merged, last.merged) < LEAST

    def row(figure: str, value: Callable[[Week], float | None], judge: bool = False, fewer: bool = False) -> dict[str, Any]:
        new, old = map(value, weeks)
        state = FEW if few else UNJUDGED if new is None or old is None else WORSE if _worse(new, old, fewer) else HELD
        return {"figure": figure, "now": _rounded(new), "before": _rounded(old), "state": state if judge else UNJUDGED}

    def nothing(judge: bool = False) -> dict[str, Any]:
        return row("none", lambda _: None, judge)

    def top(table: Callable[[Week], dict[str, float]], each: bool = False) -> list[dict[str, Any]]:
        found = table(this)
        names = sorted((name for name in found if found[name]), key=lambda name: (-found[name], name))[:TOP]
        listed = [row(name, lambda week: week.each(table(week).get(name, 0)) if each else table(week).get(name, 0), judge=each and not n) for n, name in enumerate(names)]
        return listed + [nothing(judge=each and not n) for n in range(len(listed), TOP)]

    dearest = max(sorted(this.usd), key=lambda step: this.usd[step], default="")
    panels = {
        "finish": [row("Merges a day", lambda week: week.merged / 7, True, fewer=True), row("Median hours to merge", lambda week: week.hours, True)],
        "time": top(lambda week: week.minutes, each=True),
        "rework": [row("Rounds for each merge", lambda week: week.each(week.rounds), True), *top(lambda week: week.causes), row("Rounds with no cause", lambda week: week.unset)],
        "stops": [row("Stops for each merge", lambda week: week.each(sum(week.stops.values())), True), *top(lambda week: week.stops)],
        "cost": [
            row("Spend for each merge", lambda week: week.each(week.paid), True),
            row("Share on runs with no merge", Week.share_lost, True),
            row(f"Dearest step: {dearest}", lambda week: week.each(week.usd.get(dearest, 0))) if dearest else nothing(),
            row("Rounds with no price", lambda week: week.unpriced),
        ],
    }
    return [{"question": question, "row": n, **one} for question, some in panels.items() for n, one in enumerate(some, 1)]


def tick_last(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    """Reads the whole log, so once a UTC day. Marks the day as done last, so a tick killed halfway logs the whole set again."""
    now = engine.clock()
    today = {"day": datetime.fromtimestamp(now, UTC).strftime("%Y-%m-%d")}
    with (engine.store.root / LOCK).open("a") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return  # another tick is at it, and would log the same set
        if read_state(engine.store, STATE) == today or not (events := engine.store.history()):
            return
        for one in rows(events, now, work_of(cfg)):
            engine.store.note("workshop", "week", "week_figure", **one)
        for one in verdict.trials(events):
            engine.store.note("workshop", "trial", "trial_verdict", **verdict.logged(one))
        engine.store.write(STATE, today)
