"""The plan settles odd cases from a short list, and each blocking finding says which step caused it: odd_cases.md."""

import re
from collections import Counter
from typing import Any

from ..events import NUMBER, Event, Field
from ..pipeline import contract_text
from ..review import fenced
from ..store import Run

LIMIT = 8
MARKED = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s.*\(odd case: [^)]+\)", re.IGNORECASE)


def listed(step: dict[str, Any], cell: str) -> bool:
    """Whether the step's prompt holds the list: the `tasks` of a change, unless it's small and at low risk."""
    return step["id"] == "tasks" and step.get("prompt") == "tasks.md" and cell != "S-low"


def asked(run: Run, step: dict[str, Any]) -> bool:
    return listed(step, run.cell)


def listing(run: Run, step: dict[str, Any]) -> str:
    return f"\n\n{contract_text('odd-cases.md').strip()}" if asked(run, step) else ""


def settled(plan: str) -> int:
    """The bullets of a plan that carry a case's mark."""
    lines = plan.splitlines()
    code = fenced(lines)
    return sum(number not in code and bool(MARKED.match(line)) for number, line in enumerate(lines))


def _sent(engine: Any, run: Run, step: dict[str, Any]) -> bool:
    """Whether the prompt this round was sent held the list."""
    sent = engine.store.files(run) / f"prompt-{step['id']}-{engine._round(run, step)}.md"
    return sent.exists() and "## Odd cases" in sent.read_text(encoding="utf-8").splitlines()


def _cases(engine: Any, run: Run, step: dict[str, Any]) -> int | None:
    report = engine._report(run, step)
    return settled(report.read_text(encoding="utf-8", errors="replace")) if asked(run, step) and _sent(engine, run, step) and report.exists() else None


def turn_ended(engine: Any, run: Run, step: dict[str, Any]) -> str:
    """What to tell a planner that settles too many. It's told once."""
    told = f"{step['id']}>"
    if (cases := _cases(engine, run, step)) is None or cases <= LIMIT or run.loops.get(told):
        return ""
    run.loops[told] = 1
    return (
        f"Your plan settles {cases} odd cases, over the limit of {LIMIT}. Keep the {LIMIT} that matter most, and take the others out of the plan. "
        f"Then write `{engine._report(run, step)}` again, with its verdict line."
    )


def step_finished(engine: Any, run: Run, step: dict[str, Any]) -> None:
    if (cases := _cases(engine, run, step)) is not None:
        engine.store.event(run, "odd_cases", cases=cases)


step_passed = step_finished


def figures(events: list[dict[str, Any]]) -> dict[str, int]:
    """The blocking findings by cause, most first. One logged before causes were has none, and is left out."""
    return dict(Counter(e["cause"] for e in events if e["type"] == "finding" and e["kind"] == "blocking" and "cause" in e).most_common())


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"finding_causes": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = figures(events)
    return ["Blocking findings, by cause:", "  " + ", ".join(f"{cause} {n}" for cause, n in found.items())] if found else []


EVENTS = {
    "odd_cases": Event(
        "2026-12-24",
        "A plan that was given the list of odd cases ended. A work item in cell `S-low` gets no list, and logs none.",
        {"cases": Field("how many bullets of the plan carry the mark of a case", mark=NUMBER)},
    )
}
