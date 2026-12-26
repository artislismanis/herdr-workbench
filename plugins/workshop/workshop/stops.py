"""The kinds of stop and the commands each takes: docs/reference/commands.md, Answering a stop."""

import hashlib
import re
import shlex
from collections.abc import Callable
from functools import wraps
from typing import Any

from .card import bare, spell
from .engine_base import DATA_GATES, DATA_WAIT, PLACES_ANSWER, at_gate, fix_step, on_change, usual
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
    OPEN_GATE: ("approve", "send-to"),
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
NOTE = '"<note>"'  # all that `send-to` takes at a gate that names no step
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


def line(run: Run, command: str, words: str) -> str:
    """A command as you would type it, with the words as one argument."""
    said = f'"{words}"' if not re.search(r'["$`\\!]', words) else shlex.quote(words)
    return " ".join(["workshop", *spell(command, f"{run.repo}/{run.key}"), *[said] * bool(words)])


def takes_places(run: Run) -> bool:
    return run.analysing and at_gate(run) and not run.current.get("rules")


def option(engine: Any, run: Run, text: str) -> tuple[str, str] | None:
    """The command and the words of the option that was typed at a gate, by its exact words or else its label. `Waiting on data` and `places:` count as one. Of two that fit, a no wins: docs/reference/commands.md."""
    from .features.asks import choices_of, plain  # here, as `workshop update` loads no feature file
    from .stopcards import cards  # it imports this file

    typed, said = text.strip(), plain(" ".join(text.split()))
    if not typed:
        return None
    found = cards(engine, run)
    rows = [*engine.choices(run)[0], *(row[1:] for card in found[: len(found) == 1] for row in choices_of(card))]
    hits = [(command, words) for _, command, words in rows if words.strip() == typed]
    if not hits and said == plain(DATA_WAIT) and run.current["id"] in DATA_GATES:  # no option once the run waits on data
        return "approve", DATA_WAIT
    if not hits and takes_places(run) and typed.lower().startswith(PLACES_ANSWER):
        return "approve", typed
    hits = hits or [(command, words) for label, command, words in rows if said and said in (plain(label), plain(bare(label))) or typed.casefold() == words.strip().casefold()]
    return min(hits, key=lambda hit: hit[0] == "approve", default=None)


def meant(engine: Any, run: Run, text: str) -> tuple[str, str]:
    """The command and the words for what was typed at a gate: an option, or else a change."""
    return option(engine, run, text) or (on_change(run), text)


def agreed(engine: Any, run: Run, text: str) -> str:
    """The words `workshop approve` acts on, with none for a plain yes. Refuses words that aren't a yes, before anything changed."""
    if not at_gate(run) or not text.strip():
        return ""
    from .features import gate_pick  # here, as `workshop update` loads no feature file

    if found := option(engine, run, text):
        if found[0] == "approve":
            return found[1]
        raise Refused(f"`{text}` isn't a yes at {run.repo}/{run.key}, so nothing was approved. Run `{line(run, *found)}`.")
    if takes_places(run) or gate_pick.counts(run, run.current):  # bare places, or picks from several cards, which `Engine.approve` checks
        return text
    labels = " or ".join(f"`{label}`" for label, command, _ in engine.choices(run)[0] if command == "approve")
    raise Refused(f"No option of {run.repo}/{run.key} says `{text}`, so nothing was approved. `approve` takes {labels} there. Use {ways(engine, run)}.")


def change(engine: Any, run: Run, to: str, note: str) -> tuple[str, str]:
    """The step and the note of a `send-to`. A gate that names no step takes a note alone, which comes where the step would. Refuses the words of a yes, before anything changed."""
    if not at_gate(run):
        return to, note
    alone = kind(run) == OPEN_GATE and not note.strip()
    names_step = to.strip().lower() in [step["id"] for step in run.pipeline["steps"]]
    text = note if names_step else to if alone else f"{to} {note}".strip()
    if alone and not text.strip():
        raise Refused(f"Say what to change: {ways(engine, run, but=('approve',))}. Nothing was done.")
    if not text.strip():
        return to, note
    command, words = meant(engine, run, text)
    if not command.startswith("send-to"):
        raise Refused(f"`{text}` isn't a change at {run.repo}/{run.key}, so nothing was sent. Run `{line(run, command, words)}`.")
    return ("", words) if alone else (to, note)


def instead(engine: Any, run: Run, text: str) -> str:
    """The command that does at this gate what `answer` was asked to do, or nothing where the words fit none."""
    if kind(run) not in (GATE, OPEN_GATE) or not text.strip():
        return ""
    command, words = meant(engine, run, text)
    try:
        change(engine, run, words, "") if command == "send-to" else None
    except Refused:  # the name of a step, which is no note
        return ""
    return f"`{line(run, command, words)}`"


def ways(engine: Any, run: Run, mark: str = "", but: tuple[str, ...] = ()) -> str:
    """The commands that fit, as you would type them, or `drop` where none does. `mark` opens a comment on the work item."""
    if kind(run) and not takes(engine, run):
        return f"`workshop drop {run.repo}/{run.key}`"
    found = []
    for name in takes(engine, run):
        said = mark and name in IN_COMMENTS and not at_gate(run)
        more = NOTE if name == "send-to" and kind(run) == OPEN_GATE else TAKES[name]
        words = [mark, name, more.replace('"', "")] if said else ["workshop", name, f"{run.repo}/{run.key}", more]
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


def check(engine: Any, run: Run, command: str, mark: str = "", said: str = "") -> None:
    """Refuses a command that doesn't fit the stop. At a gate, `said` is what an `answer` had to say. For a person's command alone, as workshop answers and retries by itself too."""
    if not fits(engine, run, command):
        at, (use, but) = kind(run), lead(engine, run)
        fit = instead(engine, run, said) if command == "answer" else ""
        raise Refused(f"{run.repo}/{run.key} is stopped at {at[0].lower()}{at[1:]}, which takes no `{command}`. Nothing was done. {f'Run {fit}' if fit else f'{use} {ways(engine, run, mark, but)}'}.")
    if command in ("answer", "retry"):
        reach(engine, run, retry=command == "retry")


def reach(engine: Any, run: Run, retry: bool = False) -> None:
    """Refuses words for an agent that sits at a prompt in its pane, as herdr would, before anything changed."""
    if prompted(engine, run, retry):
        then = "the run carries on by itself" if kind(run) == PROMPT else "send this again"
        raise Refused(f"The agent of {run.repo}/{run.key} is at a prompt in its pane, so it can't take this. Nothing was done. Answer the prompt in the pane, and {then}.")
