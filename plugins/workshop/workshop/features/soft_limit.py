"""The soft limit: how often each step's agent was told to finish."""

from collections import Counter
from typing import Any

from ..events import ID, NUMBER, Event, Field


def figures(events: list[dict[str, Any]]) -> dict[str, int]:
    return dict(sorted(Counter(e["step"] for e in events if e["type"] == "soft_limit").items()))


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"soft_limit_by_step": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = [f"  {step}: {n}" for step, n in figures(events).items()]
    return ["Told to finish at the soft limit, by step:", *found] if found else []


EVENTS = {
    "soft_limit": Event(
        "2026-12-23",
        "An agent step ran past its soft limit, so its agent was told to finish. It never stops the run.",
        {"step": Field("the step whose agent was told", mark=ID), "minutes": Field("the soft limit of the step", mark=NUMBER)},
    )
}
