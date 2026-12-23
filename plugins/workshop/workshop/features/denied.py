"""Denied calls: which kind of rule stops the most calls, and at which step."""

from collections import Counter
from typing import Any

from ..events import ID, NAME, Event, Field


def figures(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The count for each kind, tool and step, most first."""
    counts = Counter((e["kind"], e["tool"], e["step"]) for e in events if e["type"] == "denied")
    return [{"kind": kind, "tool": tool, "step": step, "calls": calls} for (kind, tool, step), calls in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"denied": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = [f"  {row['calls']} {row['kind']}, {row['tool']} in {row['step']}" for row in figures(events)]
    return ["Denied calls:", *found] if found else []


EVENTS = {
    "denied": Event(
        "2026-12-22",
        "A rule denied a call in an agent step's round, or in one of its subagents. Nothing of the command, its path or the message is recorded.",
        {
            "step": Field("the step whose agent made the call", mark=ID),
            "tool": Field("the tool it called", mark=NAME),
            "kind": Field("`bash_rule`, `tool_rule`, `path_rule`, `auto_mode`, `safety_check` or `guard`", mark=NAME),
        },
    )
}
