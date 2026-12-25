"""Free slots: how long a slot stood free, and whether a ready work item waited meanwhile."""

import time
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from ..engine import Engine
from ..events import NAME, NUMBER, Event, Field
from ..launch import being_prepared, load_held, running, your_pile
from ..store import SNAPSHOT, stamp

STATE = "slots.json"  # what the last tick saw, and when
GAP = 30 * 60  # seconds with no tick after which nobody knows if a slot was free
DAYS = 14  # the days the text lists, as `--json` has them all


def look(engine: Engine, cfg: dict[str, Any]) -> tuple[str, str]:
    """The slots as a tick leaves them. A limit is named without its figures, or each tick would log a new reason."""
    active = len(running(engine))
    if active >= cfg.get("max_active", 2):
        return "full", ""
    limits = {"usage limits": engine.throttle.hold_new(active), "max_waiting": your_pile(engine, cfg), "max_load": load_held(cfg)}
    if limit := next((name for name, held in limits.items() if held), ""):
        repos = engine.store.read(SNAPSHOT).get("repos", {})
        queued = ((name, item["key"]) for name in cfg["repos"] for item in repos.get(name, {}).get("items", []) if item["column"] == "queued")
        waits = any(not engine.store.exists(*work_item) and not being_prepared(engine, *work_item) for work_item in queued)
        return ("held", limit) if waits else ("empty", "")
    work_item, reason = next(iter(engine.store.read("skipped.json").items()), ("", ""))
    return ("held", f"{work_item}: {reason}") if work_item else ("empty", "")


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    """Logs only a change, or a tick after a gap, as a line a tick would soon be most of the log."""
    (state, reason), before, now = look(engine, cfg), engine.store.read(STATE), time.time()
    gap = now - before["at"] if before else 0
    gap = round(gap) if gap > GAP else 0
    if gap or (state, reason) != (before.get("state"), before.get("reason")):
        engine.store.note("workshop", "slots", "slots", state=state, reason=reason, gap=gap)
    engine.store.write(STATE, {"at": now, "state": state, "reason": reason})


def figures(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """For each UTC day, the minutes a slot stood free: `empty` with nothing queued, and `held` by reason with a ready work item waiting."""
    looks = [e for e in events if e["type"] == "slots"]
    if not looks:
        return {}
    found: dict[str, Counter[str]] = defaultdict(Counter)
    ends = [stamp(e["at"]) - e["gap"] for e in looks[1:]] + [stamp(events[-1]["at"])]
    for e, end in zip(looks, ends):
        at = datetime.fromtimestamp(stamp(e["at"]), UTC)
        while e["state"] != "full" and at.timestamp() < end:
            midnight = at.replace(hour=0, minute=0, second=0) + timedelta(days=1)
            until = min(midnight, datetime.fromtimestamp(end, UTC))
            found[f"{at:%Y-%m-%d}"][e["reason"]] += (until - at).total_seconds() / 60
            at = until
    return {day: {"empty": round(spent.pop("", 0), 1), "held": {why: round(minutes, 1) for why, minutes in spent.most_common()}} for day, spent in found.items()}


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"free_slots": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = []
    for day, spent in list(figures(events).items())[-DAYS:]:
        found.append(f"  {day}: {spent['empty']:.0f} with the queue empty, {sum(spent['held'].values()):.0f} while a ready work item waited")
        found += [f"    {minutes:.0f} {why}" for why, minutes in list(spent["held"].items())[:3]]
    return ["Minutes a slot stood free:", *found] if found else []


EVENTS = {
    "slots": Event(
        "2026-12-22",
        "A tick ended with the slots in another state than the last tick left them in, or ran after a gap.",
        {
            "state": Field("`full`, `held` when a slot is free and a ready work item waits, or `empty` when a slot is free and nothing is queued", mark=NAME),
            "reason": Field("on `held`, the limit that holds every work item, or the first work item held and why. Empty otherwise"),
            "gap": Field("the seconds since the last tick where that is over 30 minutes, else 0. No state is known for them", mark=NUMBER),
        },
    )
}
