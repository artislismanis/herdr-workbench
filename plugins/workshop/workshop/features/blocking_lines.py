"""Workshop reads the lines that say why a finding blocks, and turns one that lacks them into a note: blocking_lines.md."""

import re
from typing import Any

from ..engine import Engine
from ..events import ID, Event, Field
from ..review import fenced, finding_blocks, findings
from ..store import Run

LINES = ("Reached by", "Costs", "Caused by")
ALWAYS = ("done line", "security", "data", "empty test")
# The line of a prompt that says it asks for these. A prompt sent before it did must turn nothing into a note.
ASKED = "This holds for each finding that this prompt calls `blocking`. Workshop reads these lines, and turns a finding that lacks them into a `note`."
SAID = re.compile(rf"^[-*+\s]*[*_`]*({'|'.join(LINES)}|Always blocks)[*_`]*:[*_`]*\s*(.*[^\W_].*)$", re.IGNORECASE)
VALUE = re.compile(rf"(?<![^\W_])({'|'.join(ALWAYS)})(?![^\W_])", re.IGNORECASE)
SECURITY = re.compile(r"[\W_]*security(?![^\W_])", re.IGNORECASE)


def asked(engine: Engine, run: Run, step: dict[str, Any]) -> bool:
    """Whether the prompt this round was sent asks for the lines."""
    sent = engine.store.files(run) / f"prompt-{step['id']}-{engine._round(run, step)}.md"
    return sent.exists() and ASKED in sent.read_text(encoding="utf-8").splitlines()


def lacking(text: str) -> dict[str, str]:
    """By id, what workshop says under each blocking finding that doesn't show why it blocks."""
    found = {}
    for finding, block in zip(findings(text) or [], finding_blocks(text).values()):
        if finding["kind"] != "blocking" or SECURITY.match(finding["summary"]):
            continue
        said = _said(block)
        if not any(name == "always blocks" and VALUE.search(value) for name, value in said):
            if missing := [f"`{name}:`" for name in LINES if name.lower() not in [name for name, _ in said]]:
                found[finding["id"]] = f"Workshop turned this from `blocking` into a `note`, as it lacks {', '.join(missing)}."
    return found


def _said(block: str) -> list[tuple[str, str]]:
    lines = block.splitlines()
    code = fenced(lines)
    return [(match[1].lower(), match[2]) for number, line in enumerate(lines) if number not in code and (match := SAID.match(line))]


EVENTS = {
    "downgraded": Event(
        "2026-12-23",
        "Workshop turned blocking findings of a review or a second check into notes, as they don't say how the fault is met, what it costs and what caused it. Once a finding in each round.",
        {"step": Field("the step's id", mark=ID), "ids": Field("the ids of the findings that became notes", mark=ID)},
        {"delivery": Field("on a second check, the key of the run that built the change", mark=ID)},
    )
}
