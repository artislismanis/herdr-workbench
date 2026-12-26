"""Paces work against Claude's limits, using the file the status line saves and each tick updates from Claude's /usage.

A reading can only rise until its window resets, so an old high reading still holds. An old
low one says little, so work items then run one at a time. Holding outright would deadlock
overnight, if /usage can't be read and only running agents refresh the file.
"""

import json
import os
import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .usage import recent

WEEK = 7 * 24 * 60 * 60
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
STALE_AFTER = 30 * 60
NEAR_LIMIT = 90  # the least a window has used when it cuts a step off, whatever the figure read then
BURN_OVER = 30 * 60  # how far back the 5h window's burn rate looks
BURN_LEAST = 10 * 60  # a shorter stretch gives no rate, as one point of rounding over a minute would hold everything
DEFAULTS = {"hold_new_at": 80, "hold_steps_at": 90, "work_hours": [8, 18], "work_days": ["mon", "tue", "wed", "thu", "fri"], "reserve": 10, "weekly_pace_margin": 5, "weekly_pace_stop": 15}
WINDOWS = {"session": "five_hour", "week (all models)": "seven_day"}
LENGTHS = {"5h": 5 * 60 * 60, "7d": WEEK}
SHORT = {"five_hour": "5h", "seven_day": "7d"}
NAMES = {"5h": "5h limit", "7d": "weekly limit"}
Hours = dict[str, tuple[int, int]]  # your hours, local, by day. A day not listed has none
RESET_AT = r"(?:(?P<month>\w{3}) (?P<day>\d+), )?(?P<hour>\d+)(?::(?P<minute>\d+))?(?P<half>am|pm)"
USAGE_LINE = re.compile(rf"^Current (session|week \(all models\)): (\d+)% used\b(?:.*?resets {RESET_AT} \((?P<zone>[^)]+)\))?", re.MULTILINE)  # a window nothing has used yet has no reset
HIT = {"5-hour": "5h", "weekly": "7d"}  # a refusal's name for each window
LIMIT_HIT = re.compile(rf"hit your (?P<limit>5-hour|weekly) limit · resets {RESET_AT} \((?P<zone>[^)]+)\)")  # what `claude -p` says when it is refused


def usage_path() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME", "~/.local/state")).expanduser() / "claude-usage.json"


def reset_time(found: re.Match[str], now: float) -> float | None:
    return clock_time(*found.group("month", "day", "hour", "minute", "half", "zone"), now)


def clock_time(month: str | None, day: str | None, hour: str, minute: str | None, half: str, zone: str | None, now: float) -> float | None:
    """When a time of day read from Claude's text next comes round, in that zone, or the machine's own with none."""
    try:
        here = datetime.fromtimestamp(now, ZoneInfo(zone) if zone else None)
        clock = datetime.strptime(f"{hour}:{minute or '00'}{half}", "%I:%M%p")
        date = datetime.strptime(f"{month} {day} {here.year}", "%b %d %Y") if month else here
    except (ValueError, ZoneInfoNotFoundError):
        return None
    reset = date.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0, tzinfo=here.tzinfo)  # no tzinfo is the machine's local time
    if reset < here and not month:  # a bare time may be tomorrow
        reset += timedelta(days=1)
    elif reset < here - timedelta(days=180):  # the text gives no year, so January's reset read in December is next year's. One just gone is still this year's
        reset = reset.replace(year=here.year + 1)
    return reset.timestamp()


def within(reset: float, now: float, length: float) -> bool:
    """A reset further off than the window is long is a misreading."""
    return reset - now <= length + 3600


def live_windows(text: str, now: float) -> dict[str, dict[str, float]]:
    """What Claude's /usage says. It's text for people, so whatever can't be read keeps the saved reading."""
    windows = {}
    for found in USAGE_LINE.finditer(text):
        window, used = WINDOWS[found[1]], int(found[2])
        if found["hour"] is None:
            if used == 0:  # a new window, so whatever was saved has reset
                windows[window] = {"used_percentage": 0, "resets_at": now}
            continue
        reset = reset_time(found, now)
        if reset is not None and within(reset, now, LENGTHS[SHORT[window]]):
            windows[window] = {"used_percentage": used, "resets_at": reset}
    return windows


def hours_of(settings: dict[str, Any]) -> Hours:
    """Your hours from [throttle]: its hours table, or work_hours on each of work_days. A mistake raises, as it would otherwise mean no hours, and agents would spend what's yours."""
    limits = DEFAULTS | settings
    if "hours" in limits:
        if not isinstance(limits["hours"], dict):
            raise ValueError("[throttle] hours must be a table of days")
        listed = [(day, span, f"[throttle.hours] {day}") for day, span in limits["hours"].items()]
    else:
        if not isinstance(limits["work_days"], list):
            raise ValueError("[throttle] work_days must be a list of days")
        listed = [(day, limits["work_hours"], "[throttle] work_hours") for day in limits["work_days"]]
    found = {}
    for day, span, key in listed:
        if day not in DAYS:
            raise ValueError(f"[throttle] {'hours' if 'hours' in limits else 'work_days'}: {day!r} isn't a day. Use {', '.join(DAYS)}")
        if not (isinstance(span, list) and len(span) == 2 and all(type(hour) is int for hour in span) and 0 <= span[0] < span[1] <= 24):
            raise ValueError(f"{key} must be [start, end] in whole hours, with 0 <= start < end <= 24")
        found[day] = (span[0], span[1])
    return found


def in_hours(moment: datetime, hours: Hours) -> bool:
    start, end = hours.get(DAYS[moment.weekday()], (0, 0))
    return start <= moment.hour < end


Days = tuple[tuple[str, tuple[int, int]], ...]  # `Hours` as a cache can hold it


@lru_cache(maxsize=4096)
def _hour(at: float, days: Days) -> tuple[float, bool]:
    """When the clock hour after `at` begins, and whether `at` is in your hours."""
    moment = datetime.fromtimestamp(at)
    return (moment.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).timestamp(), in_hours(moment, dict(days))


@lru_cache(maxsize=1024)
def _whole_hours(at: float, until: float, days: Days) -> tuple[float, float]:
    """Your seconds in the clock hours from `at` that end by `until`, and where the last one ends. Kept, so the board doesn't count a long wait again on each draw."""
    total = 0.0
    while (found := _hour(at, days))[0] <= until:
        total, at = total + found[1] * (found[0] - at), found[0]
    return total, at


def working(start: float, end: float, hours: Hours = hours_of(DEFAULTS)) -> float:
    """Seconds of your time between two moments, so what stopped on Friday evening isn't red on Monday morning."""
    days, at = tuple(hours.items()), max(start, end - 30 * 86400)
    if at >= end:
        return 0.0
    first, inside = _hour(at, days)
    total, last = _whole_hours(first, end // 3600 * 3600, days) if first < end else (0.0, first)
    total += inside * (min(first, end) - at)
    while last < end:
        step, inside = _hour(last, days)
        total, last = total + inside * (min(step, end) - last), step
    return total


def until(seconds: float) -> str:
    hours, minutes = int(seconds // 3600), int(seconds % 3600 // 60)
    return f"{hours // 24}d {hours % 24}h" if hours >= 24 else f"{hours}h {minutes}m" if hours else f"{minutes}m"


def ahead(window: str, used: float, left: float) -> float:
    """Points of the window used beyond an even pace to its reset. At or below zero, it lasts."""
    return used - 100 * (1 - left / LENGTHS[window])


class Throttle:
    def __init__(self, path: Path, settings: dict[str, Any], clock: Callable[[], float] = time.time, root: Path | None = None) -> None:
        self.path, self.limits, self.clock = path, DEFAULTS | settings, clock
        self.root = root  # where the usage samples are. Without it there's no burn rate
        self.hours = hours_of(settings)
        self.live: dict[str, dict[str, float]] = {}  # the last /usage reading of this process, which the status line can't write
        self.live_at = 0.0

    def _read(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def update(self, text: str) -> None:
        self.live, self.live_at = live_windows(text, self.clock()), self.clock()
        if windows := self.live:
            fresh = self.path.with_suffix(f".{os.getpid()}.tmp")  # the tick and the board both write it, at times together
            fresh.write_text(json.dumps(self._read() | windows | {"at": self.clock()}), encoding="utf-8")
            fresh.replace(self.path)

    def _used(self, data: dict[str, Any], window: str) -> float:
        found = data.get(window) or {}
        return found.get("used_percentage", 0) if found.get("resets_at", 0) > self.clock() else 0

    def used_now(self, window: str) -> float:
        """What a window reads as a cut-off is seen, or 100 where nothing current says. A low figure is an old one, or from after a reset, so it counts as NEAR_LIMIT."""
        found = self.live.get(window) or self._read().get(window) or {}
        return max(found.get("used_percentage", 100), NEAR_LIMIT) if found.get("resets_at", 0) > self.clock() else 100

    def fallen(self, cut: dict[str, Any]) -> bool:
        """Whether a live reading since the cut-off has its window back under the limit, as after an early reset."""
        found = self.live.get(cut.get("window", ""))
        return found is not None and self.live_at > cut["at"] and found["used_percentage"] < min(cut["used"], 100)

    def snapshot(self) -> dict[str, float]:
        data = self._read()
        return {"5h": self._used(data, "five_hour"), "7d": self._used(data, "seven_day")}

    def pace(self) -> dict[str, tuple[float, float]]:
        """Each window's use, and the seconds left until it resets."""
        data = self._read()
        windows = {"5h": "five_hour", "7d": "seven_day"}
        return {name: (self._used(data, key), max(0.0, (data.get(key) or {}).get("resets_at", 0) - self.clock())) for name, key in windows.items()}

    def working(self) -> bool:
        """The hours you want some of the 5h window left for your own use."""
        return in_hours(datetime.fromtimestamp(self.clock()), self.hours)

    def _ahead(self, margin: int) -> str:
        used, left = self.pace()["7d"]
        if used < 100 and ahead("7d", used, left) <= margin:
            return ""
        return f"The {NAMES['7d']} is {used:.0f}% used with {until(left)} to go, faster than it can last."

    def _burn(self, used: float, left: float) -> float:
        """Points of the 5h window used each second, over the samples lately. A sample above the reading now means the window reset or the account changed, so only those after it count."""
        if self.root is None:
            return 0
        now = self.clock()
        rows = recent(self.root, max(now - BURN_OVER, now + left - LENGTHS["5h"]))
        higher = max((i for i, row in enumerate(rows) if row["five"] > used), default=-1)
        rows = rows[higher + 1 :]
        if not rows or now - rows[0]["at"] < BURN_LEAST:
            return 0
        return (used - rows[0]["five"]) / (now - rows[0]["at"])

    def _hold_five(self, at: str) -> str:
        """In your hours part of the window is kept for you. At any hour there's a ceiling, and a window reaching into your hours keeps a reserve. Otherwise it's held only if, rising as it has lately, it would get that far before its reset."""
        used, left = self.pace()["5h"]
        opens = self.clock() + left - LENGTHS["5h"]
        said = f"The 5h limit is {used:.0f}% used"
        if self.working() and used >= self.limits[at]:
            return f"{said}, and in working hours the rest is kept for you."
        if used >= self.limits["hold_steps_at"]:
            return f"{said}, and the rest is kept for you at any hour."
        if used >= 100 - self.limits["reserve"] and working(opens, opens + LENGTHS["5h"], self.hours):
            return f"{said}, and its window reaches your hours, so the rest is kept for you."
        if self.working():
            return ""
        rate = self._burn(used, left)
        projected = used + rate * left
        if rate <= 0 or projected < self.limits[at]:
            return ""
        reach = "pass 100%" if projected > 100 else f"reach {projected:.0f}%"
        return f"{said} and rising {rate * 3600:.0f}% an hour, so it would {reach} before its reset in {until(left)}. It's held at {self.limits[at]}%."

    def _hold(self, at: str, week_margin: str) -> str:
        """Which rules the 5h window follows depends on the hour. The week always has to last to its reset, so running short means a break."""
        return self._hold_five(at) or self._ahead(self.limits[week_margin])

    def hold_steps(self) -> str:
        """Why no new agent step may start, or nothing. Running steps always finish."""
        return self._hold("hold_steps_at", "weekly_pace_stop")

    def hold_new(self, active: int) -> str:
        """Why no new work item may start, or nothing."""
        if held := self._hold("hold_new_at", "weekly_pace_margin"):
            return held
        if active and self.clock() - self._read().get("at", 0) > STALE_AFTER:
            return "Usage data is missing or old, so one work item runs at a time."
        return ""
