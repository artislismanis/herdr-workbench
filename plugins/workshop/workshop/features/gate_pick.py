"""At a gate, a pick of the option the plan is built on starts the build, and one that settles a design asks about the queue: gate_pick.md."""

import re
from pathlib import Path
from typing import Any

from .. import stops, without_me as rules
from ..backlog import SNAPSHOT
from ..boardview import name, rank
from ..card import SETTLES, SETTLES_IF, STARTS, STARTS_IF, Card, joined, parse
from ..engine import Engine
from ..engine_base import STOPS, at_gate, counted, delivers, listed, sharing
from ..pipeline import contract_text
from ..reason_codes import CONFLICT_CALLS, kind_of, own_code, stopped_as
from ..review import section
from ..stopcards import stop_report
from ..store import Run, read_state
from ..workstreams import talked
from . import asks, question_guard

FULL = 100  # a saved backlog this long can lack an open work item: gate_pick.md
QUESTION = {"ask": str, "why_now": list, "begun": (int, float), "at": (int, float)}


# The pick


def on_a_plan(gate: dict[str, Any]) -> bool:
    return gate["kind"] == "gate" and bool(gate.get("report")) and gate["id"] != "release" and not gate.get("rules") and not gate.get("proposals")


def counts(run: Run, gate: dict[str, Any]) -> bool:
    """Whether this gate asks about the plan of a work item or of a rework. The others take no pick as a yes."""
    return on_a_plan(gate) and not (run.reviewing or run.fixing or run.analysing or run.sweeping or run.merged_by or run.deployed)


def told(run: Run, step: dict[str, Any]) -> bool:
    """Whether the step's prompt asks for the line. A reply run's own prompts say it already."""
    return not run.replying and any(gate.get("report") == step["id"] and counts(run, gate) for gate in run.pipeline["steps"])


def listing(run: Run, step: dict[str, Any]) -> str:
    return f"\n\n{contract_text('built-on.md').strip()}" if told(run, step) else ""


def effect(run: Run, found: list[Card]) -> str:
    """What a pick of the built-on option does, as its label says it, or nothing where a card of the gate names no such option."""
    if not at_gate(run) or not counts(run, run.current) or not found or any(card.built_on is None for card in found):
        return ""
    alone = len(found) == 1
    return (SETTLES if alone else SETTLES_IF) if run.preparing else STARTS if alone else STARTS_IF


def plan_of(engine: Engine, run: Run, gate: dict[str, Any]) -> str:
    report = engine._report(run, run.pipeline["steps"][run.index_of(gate["report"])])
    return report.read_text(encoding="utf-8", errors="replace") if report.exists() else ""


def settled(engine: Engine, run: Run, words: str) -> list[tuple[str, str]]:
    """The ask and the words of each pick that approves the gate, or nothing for an approve with no pick. Raises where the words aren't the options the plan is built on now."""
    if not words.strip() or not counts(run, run.current):
        return []
    _, found, problems = parse(plan_of(engine, run, run.current))
    picks = [(card.ask, "approve", dict(card.options)[card.built_on]) for card in found] if not problems and effect(run, found) else []
    built = joined("", picks)[1] if len(picks) > 1 else "".join(said for _, _, said in picks)
    if not picks or question_guard.flat(words) != question_guard.flat(built):
        raise KeyError(f"The plan of {name(run)} isn't built on that answer, so nothing was approved. `workshop needs-you` has its card as it is now. To accept the plan as it is, run `workshop approve {name(run)}`")
    return [(ask, said) for ask, _, said in picks]


def ask_of(engine: Engine, run: Run, words: str) -> str:
    """The ask of the plan's one card, where these words are an option of it, else nothing. The words of a set of picks hold each ask."""
    if not at_gate(run) or not counts(run, run.current):
        return ""
    _, found, problems = parse(plan_of(engine, run, run.current))
    return found[0].ask if not problems and len(found) == 1 and words.strip() in dict(found[0].options).values() else ""


def asks_person(run: Run) -> bool:
    """Whether the stop puts a question to the person, so words given there settle something: at the gate of a plan, or where an agent, a review or the work item asks."""
    kind = stops.kind(run)
    if kind in (stops.GATE, stops.OPEN_GATE):
        return counts(run, run.current)
    if kind == stops.FAILURE:
        return stopped_as(run, "conflict") and run.reason.startswith(CONFLICT_CALLS)
    return kind in (stops.QUESTION, stops.REVIEW_QUESTION) or kind == stops.STEP_QUESTION and kind_of(run.reason, own_code(run)) == "question"


def question_of(engine: Engine, run: Run) -> str:
    """What a stop that asks the person puts to them. A step that ended with a call has the same reason each time, so what its report asks stands in for it."""
    said = stop_report(engine, run)[1] if run.stands == "stop" else ""
    return "\n".join(section(said, "decision") or section(said, "needs you")) or run.reason


def approve(engine: Engine, cfg: dict[str, Any], run: Run, words: str) -> Run:
    """`workshop approve`, then the question on the queue where a pick settled a design and no later step asks it."""
    steps, at = run.pipeline["steps"], run.step
    asks_next = run.preparing and bool(words.strip()) and steps[at : at + 1] and steps[at].get("label") == "designed" and not any(step.get("queues") for step in steps[at + 1 :])
    done = engine.approve(run, words)
    if asks_next:
        ask_queue(engine, cfg, done, steps[at])
    return done


# The question on the queue


def named(run: Run, paths: list[str]) -> list[str]:
    """The paths among these, without words such as `none`."""
    return [path for path in paths if path.strip() and path.lower() != "n/a" and (re.search(r"[./#]", path.rstrip(".")) or (Path(run.repo_path) / path).exists())]


def shares(engine: Engine, run: Run, gate: dict[str, Any]) -> str:
    """Which deliveries that haven't landed share the work item's files, whether or not the file hold would wait for them. `nothing` is only for a list that matched none."""
    try:
        line = re.findall(r"^FILES:(.*)$", plan_of(engine, run, gate), re.MULTILINE)[-1:]
        if not (ours := named(run, talked(engine.store, run.repo, run.work_item)) or named(run, listed(line) if "".join(line).strip() else [])):
            return "not known, as the work item has no list of files"
        others = [one for one in engine.store.all() if one.repo == run.repo and one.key != run.work_item and delivers(one) and not (one.landed or one.merged_by)]
        hits = {hit.run.key: hit.path for hit in reversed(list(sharing(engine.store, engine.tools, others, ours, set(), engine.clock(), [])))}
        blank = [name(one) for one in others if one.key not in hits and not named(run, counted(engine.store, engine.tools, one)[0])]
    except Exception as failed:
        return question_guard.unread(failed)
    unlisted = [f"not known for {' and '.join(blank)}, as {'it has' if len(blank) == 1 else 'they have'} no list of files"] if blank else []
    return ", ".join([*(f"{run.repo}/{key} over `{path}`" for key, path in sorted(hits.items())), *unlisted]) or "nothing"


def ask_queue(engine: Engine, cfg: dict[str, Any], run: Run, gate: dict[str, Any]) -> None:
    """Saves the question with its facts, as the list reads files alone. It shows once the run has left the work item designed."""
    ref, lines = f"{run.repo}/{run.work_item}", []
    try:
        title = question_guard.titled(cfg, run.repo, run.work_item)
    except Exception as failed:
        title = ref
        lines.append(f"Title: {question_guard.unread(failed)}.")
    try:
        lines.append(question_guard.rated(engine, cfg, run.repo, run.work_item, "not known, as no label or prepare talk gave one"))
    except Exception as failed:
        lines.append(f"Size: {question_guard.unread(failed)}. Risk: {question_guard.unread(failed)}.")
    lines += [f"Waits on: {question_guard.waits_on(cfg, run.repo, run.work_item)}.", f"Shares files with: {shares(engine, run, gate)}."]
    try:
        if run.work_item in rules.prepare_source(cfg, run.repo).queued():
            return
    except Exception as failed:
        lines.append(f"In the queue already: {question_guard.unread(failed)}.")
    with asks.locked_state(engine) as state:
        state["queue"] = _kept(state) | {ref: {"ask": f"Queue {title}?", "why_now": lines, "begun": run.begun, "at": engine.clock()}}


def _kept(state: dict[str, Any]) -> dict[str, Any]:
    return found if isinstance(found := state.get("queue"), dict) else {}


def queue_rows(engine: Engine, state: dict[str, Any], runs: list[Run], old: bool) -> list[asks.Found]:
    """Each question on the queue that still stands. One whose work item moved some other way goes, unless `old` says the runs may be out of date."""
    kept = _kept(state)
    if not kept:
        return []
    by, backlog = {name(run): run for run in runs}, read_state(engine.store, SNAPSHOT).get("repos", {})
    found = []
    for ref, entry in list(kept.items()):
        repo, _, key = ref.partition("/")
        prep = by.get(f"{repo}/prep-{key}")
        if not asks.sound(entry, QUESTION) or ref in by or prep is None or prep.begun != entry["begun"] or prep.landed not in ("", "designed") or _moved(backlog.get(repo, {}), key, entry["at"]):
            if not old:
                del kept[ref]
        elif prep.landed:
            options = [(1, "Queue it", "queue", ""), (2, "Leave it designed", "", "")]
            found.append(asks.Found(f"{asks.QUEUE_ROW}{ref}|{entry['at']}", "queue", entry["ask"], ref=ref, why_now=entry["why_now"], options=options, holds_up="Only this work item waits.", order=(False, rank("decide")), holds=[ref], repo=repo, key=key))
    return found


def _moved(backlog: dict[str, Any], key: str, since: float) -> bool:
    """Whether a read of the backlog since the question opened has the work item queued, or proves it's no longer open."""
    if backlog.get("polled_at", 0) <= since:
        return False
    items = backlog.get("items", [])
    column = next((item["column"] for item in items if item["key"] == key), None)
    return column == "queued" or column is None and len(items) < FULL and not backlog.get("error")


def tick_last(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    """Asks the source about each work item with a question on the queue that the saved backlog doesn't list. The list and the board read files alone, so they can't."""
    backlog, unread = read_state(engine.store, SNAPSHOT).get("repos", {}), None
    for ref in _kept(read_state(engine.store, asks.STATE)):
        repo, _, key = ref.partition("/")
        if repo not in cfg["repos"] or any(item["key"] == key for item in backlog.get(repo, {}).get("items", [])):
            continue
        try:
            source = rules.prepare_source(cfg, repo)
            if source.closed(key) or key in source.queued():
                close_queue(engine, ref)
        except STOPS as failed:  # one work item that can't be read holds up no other
            unread = failed
    if unread:
        raise unread


def close_queue(engine: Engine, *refs: str) -> bool:
    """Takes these questions off the list, and says whether one was there."""
    with asks.locked_state(engine) as state:
        return any([_kept(state).pop(ref, None) for ref in refs])
