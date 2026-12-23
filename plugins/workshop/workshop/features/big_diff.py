"""A build past the size target is flagged before review: big_diff.md."""

from pathlib import Path
from typing import Any

from ..events import NUMBER, Event, Field
from ..store import Run

TARGET = 500
BUILD = "implement"


def flag(run: Run) -> str:
    lines = run.big_diff.get("lines")
    return f"Big diff: {lines} changed lines, over the target of {TARGET}." if lines else ""


def _count(engine: Any, run: Run) -> int:
    return engine.tools.sized_lines(Path(run.worktree), run.base)


def turn_ended(engine: Any, run: Run, step: dict[str, Any]) -> str:
    """What to tell a builder that ends over the target. It's told once in a run."""
    if step["id"] != BUILD or run.big_diff.get("asked") or (lines := _count(engine, run)) <= TARGET:
        return ""
    run.big_diff["asked"] = True
    return (
        f"This branch changes {lines} lines, over the target of {TARGET}. Lockfiles and generated files aren't counted. Do one of these:\n\n"
        "- Explain the size under `## Departures` in your report.\n"
        f"- Where it should be split, ask in `{engine._ask_file(run)}`, with the line count. Don't open a second branch.\n\n"
        f"Then write `{engine._report(run, step)}` again, unless you asked."
    )


def step_finished(engine: Any, run: Run, step: dict[str, Any]) -> None:
    if step["id"] != BUILD:
        return
    lines = _count(engine, run)
    if lines <= TARGET:
        run.big_diff.pop("lines", None)
        return
    told = run.big_diff.get("lines")
    run.big_diff["lines"] = lines
    engine.store.event(run, "size_flagged", lines=lines, target=TARGET)
    if not told:
        engine._notify(run, "has a big diff", flag(run))


step_passed = step_finished


EVENTS = {
    "size_flagged": Event(
        "2026-12-23",
        "A build ended with more changed lines than the size target. The run goes on.",
        {"lines": Field("lines added and deleted, without lockfiles and generated files", mark=NUMBER), "target": Field("the target it passed", mark=NUMBER)},
    )
}
