"""Guidance for a run at work, or an end to its step: note.md."""

import re
from collections.abc import Callable
from typing import Any

from .. import hidden
from ..engine import Engine
from ..engine_base import REVIEW_CALL, STOPS
from ..events import ID, NUMBER, Event, Field
from ..pipeline import is_security, moves_branch
from ..shell import ToolError
from ..store import Run
from . import Command

USAGE = "note <[repo/]key> <text> [--stop] [--no-done-line | --done-line <n> <new line>]"
PLANNER = "tasks"
SHIPS = ("draft_pr", "ci", "copilot", "gate")
HOLD = "your stop with `workshop note --stop`"
OURS = re.compile(r"You stopped it at |Done line \d+ is saved|The note at ")  # how this file words its own stops


def builds(step: dict[str, Any]) -> bool:
    return step["kind"] == "agent" and not (step.get("read_only") or step.get("interactive") or moves_branch(step) or step["id"] == PLANNER)


def _owed(run: Run, step: dict[str, Any]) -> list[dict[str, Any]]:
    """The notes this step's agent has yet to get. The planner gets each one too, which leaves it unread for the builder."""
    unread = [one for one in run.guidance if not one["read"]]
    return unread if builds(step) else [one for one in unread if not one["planned"]] if step["id"] == PLANNER else []


def _listed(notes: list[dict[str, Any]]) -> str:
    return "\n\n".join(one["text"] for one in notes)


def prompt_added(engine: Engine, run: Run, step: dict[str, Any]) -> str:
    if notes := _owed(run, step):
        return f"## A person's notes on this run\n\nFollow them. They win over the review findings where the two differ.\n\n{_listed(notes)}"
    if run.guidance and (is_security(step) or step["id"] == "ai-review"):
        return f"## A person's notes on this run\n\nThe builder is to follow these. Judge the change against them too, and never ask for what one of them rules out.\n\n{_listed(run.guidance)}"
    return ""


def turn_ended(engine: Engine, run: Run, step: dict[str, Any]) -> str:
    if not (notes := _owed(run, step)):
        return ""
    return f"A person left this before you finished. Follow it, then write `{engine._report(run, step)}` again.\n\n{_listed(notes)}"


def got(run: Run, step: dict[str, Any], sent: str) -> None:
    """Marks the notes a message to the agent held. A review that passed before a builder reads one has to read again."""
    for one in _owed(run, step):
        if one["text"] in sent:
            one["read" if builds(step) else "planned"] = True
            if builds(step):
                run.passed, run.reads = {}, {name: read for name, read in run.reads.items() if read[1] != "PASS"}


def deliver(engine: Engine, run: Run, step: dict[str, Any]) -> None:
    """Tells an agent at work what it has yet to get. A message that fails goes at the next look."""
    if run.phase != "prompted" or not (notes := _owed(run, step)):
        return
    text = f"A person left you a note while you work. Follow it and carry on with the same step. It wins over the review findings where the two differ.\n\n{_listed(notes)}"
    agent = run.step_agent or run.agent
    try:
        if engine.tools.agent_status(agent) != "working":
            return
        engine._new_turn(run, agent, text, engine.tools.tell)
    except ToolError as failed:
        engine.store.event(run, "check_failed", reason=f"note to {agent}: {failed}")
        return
    got(run, step, text)


def back_to_build(engine: Engine, run: Run, step: dict[str, Any] | None) -> bool:
    """Puts a run about to ship with an unread note at the last build step it ran. It uses up no round."""
    steps = run.pipeline["steps"]
    if not run.unread_note or run.operating or any(one.get("clash") for one in steps) or step and step["kind"] not in SHIPS and step["id"] != "pr-text":
        return False
    found = [at for at, one in enumerate(steps[: run.until or None]) if builds(one)]
    ran = [at for at in found if at < run.step and steps[at]["id"] in run.kept()]
    if not ran or found[-1] >= run.step:
        return False
    run.step, run.phase, run.next_prompt, run.sent_back, run.senders = ran[-1], "", "", "", []
    run.rounds += 1
    from . import ladder

    ladder.back(run, ran[-1], "note")
    engine._end_github_wait(run)
    engine.store.event(run, "sent_back", step=steps[ran[-1]]["id"], by="note", verdict="REJECTED")
    return True


def _end_work(engine: Engine, run: Run) -> str:
    """Ends the agent or command at work and puts the change's files back. Returns what went wrong with the files, as the run still has to stop."""
    step = run.current
    if step and step["kind"] == "agent" and run.phase == "prompted":
        engine._retire_agent(run, always=run.status == "running" and not run.step_agent)
        if run.status == "running" and not run.resumes_at:  # a stop or a usage hold has logged its own
            engine._log_spent(run, step)
        engine._let_go(run)
        if run.prompted_with:
            engine._as_before(run, step)
    wrong = ""
    try:
        if run.command_pid:
            engine.tools.stop_command(run.command_pid)
        run.command_pid, run.preflighting = 0, False
        engine._restore_proof(run)
        engine._take_out_hidden(run)
    except STOPS as failed:
        wrong = f" Its command or the proof's files need a look: {failed}. {engine._how_to_restore(run) if run.proof_laid else ''}".rstrip()
    if step and step["kind"] in ("agent", "command", "proof"):
        run.phase = ""
    engine._end_wait(run)
    engine._end_github_wait(run)
    run.queued_at, run.queued_prompt, run.wake_at, run.deadline_from, run.agent_seen, run.stalled = 0.0, "", 0.0, 0.0, "", False
    run.end_hold()
    return wrong


def _stopped_for(run: Run) -> str:
    """Why the run had stopped before this note, which stays first: it can warn of changed hooks or a secret. An earlier note's own words go."""
    if run.status == "running" or not run.reason:
        return ""
    earlier, _, last = run.reason.rpartition("\n\n")
    kept = earlier if OURS.match(last) else run.reason
    return f"{kept}\n\n" if kept else ""


def _stop(engine: Engine, run: Run, reason: str) -> None:
    engine._park(run, reason, yours=True)
    run.hold_reason = HOLD
    engine.save(run)


def _stop_check(engine: Engine, run: Run) -> str:
    """Ends a second check or an independent review. Its agent is given none of the note: note.md."""
    name, at = f"{run.repo}/{run.key}", run.current["id"] if run.current else ""
    if run.status != "running":
        raise ToolError(f"{name} isn't running, so there's nothing to stop. `workshop drop {name}` ends a stopped one.")
    wrong = _end_work(engine, run)
    engine.store.event(run, "note_left", step=at, stop=True, line=0)
    again = "starts a new check" if run.check_of else "starts the review again"
    _stop(engine, run, f"You stopped it at {at} with a note.{wrong} `workshop retry {name}` {again}, or `workshop drop {name}` ends it.")
    return f"{name} is stopped, with no verdict."


def _parsed(argv: list[str]) -> tuple[str, str, bool, bool, tuple[str, str] | None]:
    words, stop, same, changed, rest = [], False, False, None, iter(argv)
    for word in rest:
        if word == "--stop":
            stop = True
        elif word == "--no-done-line":
            same = True
        elif word == "--done-line":
            if changed:
                raise ToolError("A note changes one done line. Leave a note for each. Nothing is sent yet.")
            changed = (next(rest, ""), " ".join(next(rest, "").split()))
        else:
            words.append(word)
    if len(words) != 2 or words[1].startswith("--") or not words[1].strip() or same and changed or changed and (not changed[1] or changed[1].startswith("--")):
        raise ToolError(f"Say `workshop {USAGE}`, with the text and the new line each in quotes.")
    return words[0], words[1].strip(), stop, same, changed


def _checked(engine: Engine, run: Run, text: str) -> None:
    """Refuses what no build step would read, or what would give it a hidden test."""
    if run.operating:
        raise ToolError(f"{run.repo}/{run.key} has merged, so no step reads a note.")
    if run.status == "done":
        raise ToolError(f"{run.repo}/{run.key} has finished, so no step reads a note. Send it back with `workshop reject {run.repo}/{run.key} --to implement \"<text>\"`.")
    if not any(builds(step) for step in run.pipeline["steps"]):
        raise ToolError(f"{run.repo}/{run.key} has no build step to read a note.")
    if hidden.names_one(engine.store.files(run) / hidden.FOLDER, text, run.hidden_entries):
        raise ToolError("That names a hidden test, which the builder must not see. Say what the change should do instead.")


def _new_plan(engine: Engine, run: Run, same: bool, changed: tuple[str, str] | None) -> str:
    """The task list with its done line changed, or nothing where none changes. Asks where the call doesn't say."""
    ids = [step["id"] for step in run.pipeline["steps"]]
    path = engine.store.files(run) / "tasks.md"
    tasks = path.read_text(encoding="utf-8") if PLANNER in ids and run.step > ids.index(PLANNER) and path.exists() else ""
    lines = hidden.done_lines(tasks)
    if changed:
        number = int(changed[0]) if re.fullmatch(r"[1-9]\d*", changed[0], re.ASCII) else 0
        if not 1 <= number <= len(lines):
            raise ToolError(f"{changed[0] or 'That'} isn't the number of a done line. The plan has {len(lines)}.")
        return hidden.reworded(tasks, number, changed[1])
    if lines and not same:
        listed = "\n".join(f"  {number}. {line}" for number, line in enumerate(lines, 1))
        raise ToolError(f"Does the note change one of these done lines? Nothing is sent yet.\n{listed}\nAdd `--no-done-line` if it changes none, or `--done-line <n> \"<new line>\"` for the one it changes.")
    return ""


def note(engine: Engine, argv: list[str]) -> str:
    key, text, stop, same, changed = _parsed(argv[1:])
    run = engine.store.find(key)
    name, step = f"{run.repo}/{run.key}", run.current
    if stop and run.independent and not changed:  # a second check is one too
        return _stop_check(engine, run)
    _checked(engine, run, f"{text}\n{changed[1] if changed else ''}")
    plan = _new_plan(engine, run, same, changed)
    if changed:
        text += f"\n\nDone line {changed[0]} of the plan is now: {changed[1]}"
    going, at = run.status == "running", step["id"] if step else ""
    writer = run.pipeline["steps"][run.index_of(hidden.STEP)] if hidden.in_pipeline(run.pipeline) else None
    rewrite = bool(plan and writer and run.step >= run.index_of(hidden.STEP))
    moves = rewrite and at != hidden.STEP
    before, wrong = _stopped_for(run), ""
    if going and stop or rewrite or going and run.diagnosis.get(at) == "asked":
        wrong = _end_work(engine, run)
    run.guidance.append({"text": text, "read": False, "planned": False})
    engine._new_guidance(run)
    engine.store.event(run, "note_left", step=at, stop=stop, line=int(changed[0]) if changed else 0)
    was = run.status, run.reason, run.hold_reason
    if going and stop or rewrite:  # note.md, "A note cut short can leave the run stopped"
        then = "Leave it again before you retry, or the build goes on with the old hidden tests." if rewrite else "A retry starts the step again."
        run.status, run.reason, run.hold_reason = "parked", f"{before}The note at {at} was cut short. {then}", HOLD
    engine.save(run)
    engine._note(run, "answers.md", f"A person's note:\n\n{text}")  # note.md, "A note cut short can leave the run stopped"
    if plan:
        (engine.store.files(run) / "tasks.md").write_text(plan, encoding="utf-8")
    run.status, run.reason, run.hold_reason = was
    if moves:
        try:
            engine._send_back(run, "", hidden.STEP, stopped=True, go=False)
        except STOPS as failed:
            _stop(engine, run, f"{before}Done line {changed[0]} is saved, but the run couldn't go back to {hidden.STEP}: {failed}. `workshop retry {name} --to {hidden.STEP}` tries again. Start it no other way, or the build goes on with the old hidden tests.")
            raise ToolError(run.reason) from failed
        before = "" if before.startswith(REVIEW_CALL) else before  # note.md, "A note starts no stopped run"
        run.heed_note = False  # the text is in the prompts, and feedback.md has none of it
    if going and stop or rewrite and not going:
        moved = f" It waits at {hidden.STEP}." if moves else ""
        way = "workshop answer" if run.current and run.current["kind"] == "agent" else "workshop retry"
        failed = f" {engine._failed_so_far(run)}".rstrip()
        _stop(engine, run, f"{before}You stopped it at {at} with a note.{moved}{wrong}{failed} `{way} {name} \"<text>\"` sets it going again.")
        return f"{name} is stopped, and its next build step gets the note."
    if step and going and not rewrite:
        deliver(engine, run, step)
    engine.save(run)
    if going:
        run = engine.advance(run)
    if rewrite:
        return f"Changed done line {changed[0]}. {name} is at {hidden.STEP}, and its next build step gets the note."
    return f"{name} has the note at {at}." if not run.unread_note else f"Kept the note for the next build step of {name}."


def note_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    locked(lambda: print(note(engine, argv)))


COMMANDS = {"note": Command(USAGE, 2, note_command)}

EVENTS = {
    "note_left": Event(
        "2026-12-23",
        "You left a note for a run with `workshop note`. Its text is never logged.",
        {"step": Field("the step the run was at", mark=ID), "stop": Field("whether you ended the step", mark=NUMBER), "line": Field("the number of the done line it changed, 0 where none", mark=NUMBER)},
    )
}
