"""Guidance for a run at work, or an end to its step: note.md."""

import re
from collections.abc import Callable
from typing import Any

from .. import hidden
from ..engine import Engine
from ..engine_base import FROM_PRINCIPAL, REVIEW_CALL, STOPS
from ..events import ID, NAME, NUMBER, Event, Field
from ..pipeline import is_security, moves_branch
from ..reason_codes import ON_HOLD
from ..shell import ToolError
from ..store import Run
from . import Command, hidden_check

USAGE = "note <[repo/]key> <text> [--stop] [--no-done-line | --done-line <n> <new line>]"
PLANNER = "tasks"
SHIPS = ("draft_pr", "ci", "copilot", "gate")
HOLD = "your stop with `workshop note --stop`"
LEAD = "lead"  # who left a note that is no word of a person
CHAT = "principal"  # who sent a note with this command from the tab of the Principal
LEAD_HOLD = "a done line the Principal changed"
HOLDS = {LEAD: LEAD_HOLD, CHAT: "a stop of the Principal with `workshop note --stop`"}
WEIGHED = "The Principal, an agent, settled a clash between two plans. No person decided it."
OURS = re.compile(r"You stopped it at |The Principal stopped it at |The Principal changed its plan at |Done line \d+ is saved|The note at ")  # how this file words its own stops


def builds(step: dict[str, Any]) -> bool:
    return step["kind"] == "agent" and not (step.get("read_only") or step.get("interactive") or moves_branch(step) or step["id"] == PLANNER)


def _owed(run: Run, step: dict[str, Any]) -> list[dict[str, Any]]:
    """The notes this step's agent has yet to get. The planner gets each one too, which leaves it unread for the builder."""
    unread = [one for one in run.guidance if not one["read"]]
    return unread if builds(step) else [one for one in unread if not one["planned"]] if step["id"] == PLANNER else []


def _worded(notes: list[dict[str, Any]], yours: str, leads: str, chats: str) -> str:
    """The notes of a person, the picks of the Principal and what it sent by command, each under its own opening."""
    kinds = (
        (yours, [one["text"] for one in notes if one.get("by") not in (LEAD, CHAT)]),
        (leads, [one["text"] for one in notes if one.get("by") == LEAD]),
        (chats, [one["text"] for one in notes if one.get("by") == CHAT]),
    )
    return "\n\n".join("\n\n".join([opening, *texts]) for opening, texts in kinds if texts)


def prompt_added(engine: Engine, run: Run, step: dict[str, Any]) -> str:
    leads = f"## Notes of the Principal on this run\n\n{WEIGHED}"
    chats = f"## Notes from the Principal on this run\n\n{FROM_PRINCIPAL}"
    if notes := _owed(run, step):
        return _worded(notes, "## A person's notes on this run\n\nFollow them. They win over the review findings where the two differ.", f"{leads} Follow each pick. It rules out no review finding.", f"{chats} Follow them, but a review finding wins where the two differ.")
    if run.guidance and (is_security(step) or step["id"] == "ai-review"):
        return _worded(run.guidance, "## A person's notes on this run\n\nThe builder is to follow these. Judge the change against them too, and never ask for what one of them rules out.", f"{leads} The builder is to follow each pick. Judge the change against it too. It rules out no finding, so file each one you would file without it.", f"{chats} The builder is to follow them. File each finding you would file without them.")
    return ""


def turn_ended(engine: Engine, run: Run, step: dict[str, Any]) -> str:
    if not (notes := _owed(run, step)):
        return ""
    then = f"Follow it, then write `{engine._report(run, step)}` again."
    return _worded(notes, f"A person left this before you finished. {then}", f"The Principal left this before you finished. {WEIGHED} {then}", f"The Principal left this before you finished. {FROM_PRINCIPAL} A review finding wins where the two differ. {then}")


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
    then = "Follow it and carry on with the same step."
    text = _worded(notes, f"A person left you a note while you work. {then} It wins over the review findings where the two differ.", f"The Principal left you a note while you work. {WEIGHED} {then} It rules out no review finding.", f"The Principal left you a note while you work. {FROM_PRINCIPAL} {then} A review finding wins where the two differ.")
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
    engine.store.event(run, "sent_to", step=steps[ran[-1]]["id"], by="note", sender="note", verdict="REJECTED")
    return True


def _end_work(engine: Engine, run: Run) -> str:
    """Ends the agent or command at work and puts the change's files back. Returns what went wrong with the files, as the run still has to stop."""
    step, tested = run.current, run.phase.startswith("proof-")
    if step and step["kind"] == "agent" and (tested or run.phase == "prompted"):
        engine._retire_agent(run, always=run.stands == "working" and not run.step_agent)
        if run.stands == "working" and not run.resumes_at and not tested:  # a stop, a usage hold or the end of a review has logged its own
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
    if run.stands == "working" or not run.reason:
        return ""
    earlier, _, last = run.reason.rpartition("\n\n")
    kept = earlier if OURS.match(last) else run.reason
    return f"{kept}\n\n" if kept else ""


def _stop(engine: Engine, run: Run, reason: str, by: str = "") -> None:
    engine._park(run, reason, ON_HOLD, yours=by != LEAD)
    run.hold_reason = HOLDS.get(by, HOLD)
    engine.save(run)


def _stop_check(engine: Engine, run: Run, by: str) -> str:
    """Ends a second check or a second AI review. Its agent is given none of the note: note.md."""
    name, at = f"{run.repo}/{run.key}", run.current["id"] if run.current else ""
    if run.stands != "working":
        raise ToolError(f"{name} isn't running, so there's nothing to stop. `workshop drop {name}` ends a stopped one.")
    wrong = _end_work(engine, run)
    engine.store.event(run, "note_left", step=at, stop=True, line=0)
    again = "starts a new check" if run.check_of else "starts the review again"
    did = "The Principal stopped it" if by == CHAT else "You stopped it"
    _stop(engine, run, f"{did} at {at} with a note.{wrong} `workshop retry {name}` {again}, or `workshop drop {name}` ends it.", by)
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
    if run.stands == "finished":
        raise ToolError(f"{run.repo}/{run.key} has finished, so no step reads a note. Send it back with `workshop send-to {run.repo}/{run.key} build \"<text>\"`.")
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


def note(engine: Engine, argv: list[str], by: str = "") -> str:
    """Leaves a note. `by` is `LEAD` for a pick of the Principal and `CHAT` for its own command, so no text gives either as the word of a person."""
    key, text, stop, same, changed = _parsed(argv[1:])
    run = engine.store.find(key)
    name, step = f"{run.repo}/{run.key}", run.current
    by = by or (CHAT if engine.principal else "")
    if stop and run.independent and not changed:  # a second check is one too
        return _stop_check(engine, run, by)
    _checked(engine, run, f"{text}\n{changed[1] if changed else ''}")
    plan = _new_plan(engine, run, same, changed)
    if changed:
        text += f"\n\nDone line {changed[0]} of the plan is now: {changed[1]}"
    going, at = run.stands == "working", step["id"] if step else ""
    writer = run.pipeline["steps"][run.index_of(hidden.STEP)] if hidden.in_pipeline(run.pipeline) else None
    rewrite = bool(plan and writer and run.step >= run.index_of(hidden.STEP))
    moves = rewrite and at != hidden.STEP
    before, wrong = _stopped_for(run), ""
    if rewrite:
        hidden_check.forget(run)
    tests = bool(step and step["kind"] == "agent" and run.phase.startswith("proof-"))  # a review's, which starts again with the note
    if going and stop or rewrite or going and (tests or run.diagnosis.get(at) == "asked"):
        wrong = _end_work(engine, run)
    run.guidance.append({"text": text, "read": False, "planned": False, "by": by})
    engine._new_guidance(run)
    engine.store.event(run, "note_left", step=at, stop=stop, line=int(changed[0]) if changed else 0, by=by)
    was = run.stands, run.reason, run.hold_reason, run.reason_code
    if going and stop or rewrite:  # note.md, "A note cut short can leave the run stopped"
        then = "Leave it again before you retry, or the build goes on with the old hidden tests." if rewrite else "A retry starts the step again."
        run.stands, run.reason, run.hold_reason, run.reason_code = "stop", f"{before}The note at {at} was cut short. {then}", HOLDS.get(by, HOLD), ON_HOLD
    engine.save(run)
    engine._note(run, "answers.md", _worded(run.guidance[-1:], "A person's note:", f"A note of the Principal. {WEIGHED}", FROM_PRINCIPAL))  # note.md, "A note cut short can leave the run stopped"
    if plan:
        (engine.store.files(run) / "tasks.md").write_text(plan, encoding="utf-8")
    run.stands, run.reason, run.hold_reason, run.reason_code = was
    if moves:
        try:
            engine._send_back(run, "", hidden.STEP, stopped=True, go=False)
        except STOPS as failed:
            _stop(engine, run, f"{before}Done line {changed[0]} is saved, but the run couldn't go back to {hidden.STEP}: {failed}. `workshop send-to {name} {hidden.STEP}` tries again. Start it no other way, or the build goes on with the old hidden tests.", by)
            raise ToolError(run.reason) from failed
        before = "" if before.startswith(REVIEW_CALL) else before  # note.md, "A note starts no stopped run"
        run.heed_note = False  # the text is in the prompts, and feedback.md has none of it
    if going and stop or rewrite and not going:
        moved = f" It waits at {hidden.STEP}." if moves else ""
        failed = f" {engine._failed_so_far(run)}".rstrip()
        did = {LEAD: "The Principal changed its plan", CHAT: "The Principal stopped it"}.get(by, "You stopped it")
        _stop(engine, run, f"{before}{did} at {at} with a note.{moved}{wrong}{failed} `workshop retry {name} \"<text>\"` sets it going again.", by)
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
        "You or the Principal left a note for a run with `workshop note`, or the Principal left one after a clash of two plans. Its text is never logged.",
        {"step": Field("the step the run was at", mark=ID), "stop": Field("whether you ended the step", mark=NUMBER), "line": Field("the number of the done line it changed, 0 where none", mark=NUMBER)},
        {"by": Field("`lead` where the Principal left it after a clash, `principal` where it ran `workshop note` itself, else empty", "2026-12-24", mark=NAME)},
    )
}
