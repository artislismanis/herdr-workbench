"""The kinds of stop and the commands each takes: docs/reference/commands.md, Answering a stop."""

import hashlib
import re
from collections.abc import Callable
from functools import wraps
from typing import Any

from .engine_base import DATA_WAIT, at_gate, fix_step, usual
from .reason_codes import own_code
from .store import Run

Choices = tuple[list[tuple[str, str, str]], str, str]

GATE = "A gate"
OPEN_GATE = "A gate that names no step for a change"
QUESTION = "A question"
REVIEW_QUESTION = "A question a review asks before it ends"
STEP_QUESTION = "A question a step ends with"
PROMPT = "A prompt in the pane of the agent"
FAILURE = "A failure"
EDIT = "A diff to a protected file"
PAGE = "A page that waits to be published"
FITS = {
    GATE: ("approve", "send-to"),
    OPEN_GATE: ("approve", "send-to", "answer"),
    QUESTION: ("answer",),
    REVIEW_QUESTION: ("answer", "send-to"),
    STEP_QUESTION: ("answer", "retry", "override", "send-to"),
    PROMPT: ("retry", "override", "send-to"),
    FAILURE: ("retry", "override", "send-to"),
    EDIT: ("apply-edit", "retry", "override", "send-to"),
    PAGE: ("published", "retry", "send-to"),
}
QUEUED = ("retry", "send-to")  # what a run whose answer waits for a free slot takes, though it isn't stopped
TAKES = {"approve": "", "send-to": '<step> "<note>"', "answer": '"<text>"', "retry": '"<note>"', "override": '"<note>"', "apply-edit": "", "published": '<publisher> "<link>"'}  # a command that isn't here keeps its own rules
IN_COMMENTS = ("answer", "retry", "override", "send-to")  # a comment settles no gate
HOLDS_ITS_STOP = ("approve", "send-to", "answer", "retry", "override", "merge-listed")  # each takes the stop as it starts
NO_STOP = "none"
MOVED = "has moved on, so nothing was sent."
SAID_MOVED = re.compile(rf"{re.escape(MOVED)}|Decision \d+ is gone\.")  # the board reads a refusal back from the command's output


class Refused(KeyError):
    """A command that can't apply, refused before anything changed."""


def ident(run: Run, events: list[dict[str, Any]]) -> str:
    """What a run waits on, from its own events. Numbers on the list of open decisions and saved clicks are tied to this text."""
    ref, step = f"{run.repo}/{run.key}", run.current["id"] if run.current else ""
    if run.your_turn:
        return f"run|{ref}|talk|{sum(e['type'] == 'step' and e.get('state') == 'running' for e in events)}|{step}"
    if run.stands not in ("stop", "wait"):
        return f"run|{ref}|draft|{sum(e['type'] == 'step' and e.get('state') == 'done' for e in events)}|{run.pr}"
    return f"run|{ref}|{sum(e.get('held_as') in ('stop', 'wait') for e in events)}|{run.stands}|{step}|{run.sent}|{run.reason}"


def mark(run: Run, events: list[dict[str, Any]]) -> str:
    """Which stop a run is at, the one rule for whether two are the same: features/asks.md. No event is logged for a turn of a talk, so its time counts too."""
    if not (run.your_turn or run.stands in ("stop", "wait")):
        return NO_STOP
    told = f"{ident(run, events)}|{run.turn_at if run.your_turn else ''}"
    return hashlib.sha256(told.encode("utf-8", "surrogatepass")).hexdigest()


def kind(run: Run) -> str:
    """The kind of the stop a run is at, or nothing where it isn't stopped. The one place that tells them apart."""
    if run.stands not in ("stop", "wait"):
        return ""
    reads = (run.current or {}).get("kind") == "agent"  # an agent step, the only kind that can read an answer
    if run.stands == "stop":
        if not reads or run.over_budget or own_code(run) != "question":
            return FAILURE
        return PROMPT if run.phase == "prompted" else STEP_QUESTION
    if run.found_late:
        return QUESTION
    if run.over_budget or own_code(run) in ("budget", "broken"):
        return FAILURE
    if run.edit_digest:
        return EDIT
    if at_gate(run):
        return GATE if usual(run) else OPEN_GATE
    if run.analysing and run.current is None:
        return PAGE
    if not (reads or run.independent and run.offered):
        return FAILURE
    return REVIEW_QUESTION if fix_step(run) else QUESTION


def takes(engine: Any, run: Run) -> tuple[str, ...]:
    """The row of the stop, or of a queued answer, less what can't act on this run."""
    return tuple(name for name in FITS.get(kind(run), QUEUED if run.queued_at else ()) if engine.can(run, name))


def fits(engine: Any, run: Run, command: str) -> bool:
    """Whether the stop takes this command, which can have its step after it."""
    name = command.partition(" ")[0]
    return not kind(run) or name not in TAKES or name in takes(engine, run)


def only_fitting(choices: Callable[[Any, Run], Choices]) -> Callable[[Any, Run], Choices]:
    """Leaves out what the stop refuses of what `Engine.choices` offers."""

    @wraps(choices)
    def offered(engine: Any, run: Run) -> Choices:
        if kind(run) and not takes(engine, run):
            return [], "", ""
        options, typed, command = choices(engine, run)
        return [one for one in options if fits(engine, run, one[1])], typed, command if fits(engine, run, command) else takes(engine, run)[0]

    return offered


def reply(engine: Any, run: Run, text: str, where: str) -> tuple[str, str, Callable[[Run], Run]]:
    """What `workshop answer` sends: the command, the words and the act. A gate with no step to go to takes a label of its card, or the words as a no."""
    if not at_gate(run):
        return "answer", text, lambda run: engine.answer(run, text, where=where)
    said = text.strip().lower()
    if run.current["kind"] == "gate" and said == DATA_WAIT.lower():
        return "answer", DATA_WAIT, engine.wait_on_data
    command, words = next(((command, words) for label, command, words in engine.choices(run)[0] if label.strip().lower() == said), ("answer", text))
    return ("approve", "", engine.approve) if command == "approve" else ("answer", words, lambda run: engine.reject(run, words))


def ways(engine: Any, run: Run, mark: str = "", but: tuple[str, ...] = ()) -> str:
    """The commands that fit, as you would type them, or `drop` where none does. `mark` opens a comment on the work item."""
    if kind(run) and not takes(engine, run):
        return f"`workshop drop {run.repo}/{run.key}`"
    found = []
    for name in takes(engine, run):
        said = mark and name in IN_COMMENTS and not at_gate(run)
        words = [mark, name, TAKES[name].replace('"', "")] if said else ["workshop", name, f"{run.repo}/{run.key}", TAKES[name]]
        found += [f"`{' '.join(filter(None, words))}`"] * (name not in but)
    return " or ".join(filter(None, [", ".join(found[:-1]), *found[-1:]]))


def prompted(engine: Any, run: Run, retry: bool = False) -> bool:
    """Whether a prompt in the pane is in the way of an answer, or of a `retry`. The one place that asks, and a queued answer takes a `retry` alone."""
    return bool(kind(run) or retry and run.queued_at) and engine.prompt_up(run, retry)


def lead(engine: Any, run: Run, verb: str = "use") -> tuple[str, tuple[str, ...]]:
    """The words a refusal puts before the commands that fit, and those to leave out, as a prompt in the pane decides both."""
    retry = prompted(engine, run, retry=True)
    if kind(run) == PROMPT:
        return f"If the prompt is still up, answer it in the pane, and the run carries on by itself. Or {verb}", ("retry",) if retry else ()
    if retry or prompted(engine, run):
        return f"Answer the prompt in the pane of its agent first. Then {verb}", ()
    return verb.capitalize(), ()


def check(engine: Any, run: Run, command: str, mark: str = "") -> None:
    """Refuses a command that doesn't fit the stop. For a person's command alone, as workshop answers and retries by itself too."""
    if not fits(engine, run, command):
        at, (use, but) = kind(run), lead(engine, run)
        raise Refused(f"{run.repo}/{run.key} is stopped at {at[0].lower()}{at[1:]}, which takes no `{command}`. Nothing was done. {use} {ways(engine, run, mark, but)}.")
    if command in ("answer", "retry"):
        reach(engine, run, retry=command == "retry")


def reach(engine: Any, run: Run, retry: bool = False) -> None:
    """Refuses words for an agent that sits at a prompt in its pane, as herdr would, before anything changed."""
    if prompted(engine, run, retry):
        then = "the run carries on by itself" if kind(run) == PROMPT else "send this again"
        raise Refused(f"The agent of {run.repo}/{run.key} is at a prompt in its pane, so it can't take this. Nothing was done. Answer the prompt in the pane, and {then}.")
