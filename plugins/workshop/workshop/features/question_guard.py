"""The hooks on a question box in the Principal: which box may open while a run is live, and what the person clicked in one. See question_guard.md, and without_me.md for what a click allows."""

import hashlib
import json
import os
import re
import shlex
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .. import acting, stops
from .. import without_me as rules
from ..engine import STOPS, Engine
from ..card import bare, joined, spell
from ..engine_base import at_gate, holding, sharing
from ..launch import never_holds
from ..pipeline import ID
from ..shell import ToolError
from ..sources import CommandSource, MarkdownSource, owner
from ..store import Run, read_state
from ..tools import claude_settings
from ..transcripts import fields
from ..workstreams import talked
from . import Command, asks
from .hide_tokens import MANAGED, hide

GOES = "agent-settings/goes"  # under a folder the Principal is already refused writes to
LASTS = 24 * 3600  # seconds a click counts
NOT_NOW = "Not now"
MARK = re.compile(r"\s*\(recommended\)\s*$", re.I)
QUEUE_IT = re.compile(r"Queue (\S+/\S+)")
NO_MERGE = "Merging the listed PRs is left out, as a click here merges nothing."
CLICK = dict.fromkeys(("kind", "ref", "title", "rated", "stop", "card", "command", "words", "said"), str)


def flat(text: object) -> str:
    return " ".join(str(text).split())


def unmarked(label: object) -> str:
    return MARK.sub("", flat(label))


def file_of(kind: str, ref: str) -> str:
    """One file for each work item or gate, so a new click takes the place of the last."""
    return f"{GOES}/{kind}-{hashlib.sha256(ref.encode()).hexdigest()[:24]}.json"


def noted(call: object) -> str:
    return f"{GOES}/asked-{call}.json" if re.fullmatch(ID, str(call)) else ""


# What workshop says of a work item or a gate


def unread(failed: Exception) -> str:
    return f"not known, as it can't be read: {flat(failed).rstrip('.') or type(failed).__name__}"


def titled(cfg: dict[str, Any], name: str, key: str) -> str:
    return f"{name}/{key}: {flat(rules.prepare_source(cfg, name).get(key).title)}"


def rated(engine: Engine, cfg: dict[str, Any], name: str, key: str, none: str = "not rated") -> str:
    size, risk = rules.rating(engine, cfg, name, {key: rules.prepare_source(cfg, name).work_item.labels(key)})
    return f"Size: {size or none}. Risk: {risk or none}."


def work_item_facts(engine: Engine, cfg: dict[str, Any], ref: str) -> dict[str, str]:
    """The title and the rating, which a click is tied to."""
    name, _, key = ref.partition("/")
    if name not in cfg["repos"]:
        raise ToolError(f"No repo is called {name}. Name the work item as <repo>/<key>, with a repo from {', '.join(cfg['repos'])}.")
    return {"title": titled(cfg, name, key), "rated": rated(engine, cfg, name, key)}


def waits_on(cfg: dict[str, Any], name: str, key: str) -> str:
    try:
        source = rules.prepare_source(cfg, name).work_item
        if isinstance(owner(source, key)[0], (CommandSource, MarkdownSource)):
            return "not known, as its source holds no blockers"
        why = source.guard(key)
        found = re.fullmatch(r"blocked by (.+)\.", why)
    except Exception as failed:  # one fact that can't be read hides no other: gate_pick.md
        return unread(failed)
    return found[1] if found else f"not known: {flat(why).rstrip('.')}" if why else "nothing"


def clashes(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> str:
    if not (ours := talked(engine.store, name, key)):
        return "not known, as it has no list of files"
    try:
        runs = holding(engine.store, name, cfg["repos"][name].get("overlap_waits_for", "pr"), engine.tools)
        hits = [hit for hit in sharing(engine.store, engine.tools, runs, ours, {key}, engine.clock(), never_holds(cfg, name)) if not hit.left_out]
    except STOPS as failed:
        return f"not known, as it can't be read: {flat(failed)}"
    return ", ".join(f"{name}/{hit.run.key} over `{hit.path}`" for hit in hits) or "nothing"


def gate_facts(engine: Engine, cfg: dict[str, Any], run: Run, one: asks.Found) -> dict[str, str]:
    """The title, the rating, the stop and the card, which a click is tied to."""
    try:
        work_items = rules.pr_work_items(engine, cfg, run.repo, run.pr)[1] if run.on_a_pr else {run.work_item: rules.prepare_source(cfg, run.repo).work_item.labels(run.work_item)}
        risk = rules.rating(engine, cfg, run.repo, work_items, run.cell)[1] or "not rated"
    except STOPS as failed:  # a sweep has no work item to rate
        risk = f"not known, as it can't be read: {flat(failed).rstrip('.')}"
    step = run.current["id"] if run.current else ""
    return {"title": f"{asks.name(run)}: {flat(engine.source_for(run).get(run.key).title)}", "rated": f"Risk: {risk}. Step: {step}.", "stop": one.ident, "card": card_hash(one)}


def card_hash(one: asks.Found) -> str:
    """Changes with any question, reason or option of the gate. What waits on the gate is left out, as that can change while the box is open."""
    return hashlib.sha256(repr(one.cards).encode()).hexdigest()


def gate_row(engine: Engine, run: Run) -> asks.Found:
    return asks.run_row(engine, run, engine.store.history(), engine.store.all(), False)


def gate_cards(one: asks.Found) -> list[asks.Found]:
    """A row for each question of the gate, with the options a click may send. A merge is never one."""
    return [asks.Found(one.ident, one.kind, flat(card.question), ref=one.ref, why_now=[flat(line) for line in asks.reasons(card)], options=[o for o in asks.choices_of(card) if o[2] != "merge-listed"], picked=asks.numbered(card)[0] if card.recommended else None, cards=[card], run=one.run) for card in one.cards]


def labelled(one: asks.Found) -> list[tuple[str, str, str]]:
    """Each option as its whole text, a short label and its gain and cost. An agent writes the gain after the first full stop, and workshop writes its own after a colon. What a pick at a gate does comes after the gain. A short label that another option can be read as gives way to the whole text."""
    found = []
    for _, text, _, words in one.options:
        whole = flat(text.replace(" (recommended)", ""))
        does = flat(text.removeprefix(words)) if text != words and bare(text) == words else ""
        label, gain = (whole.removesuffix(does).strip().split(". " if does or text == words else ": ", 1) + [""])[:2]
        found.append((whole, label.rstrip("."), f"{gain} {does}".strip()))
    names = [{asks.plain(unmarked(name)) for name in row[:2]} for row in found]  # as `picked` matches a click
    return [row if sum(asks.plain(unmarked(row[1])) in both for both in names) == 1 else (row[0], row[0], "") for row in found]


# Before the box opens


def boxed(cfg: dict[str, Any], runs: list[Run], question: dict[str, Any]) -> tuple[str, str]:
    """The kind and name of the work item or gate a question is about, or two blanks for any other question. A gate is the first run the text names."""
    for option in options_of(question):
        if found := QUEUE_IT.fullmatch(unmarked(option.get("label"))):
            return "ticket", found[1]
    named = (ref.rstrip(".:") for ref in asks.NAMED.findall(str(question.get("question", ""))))
    first = next((ref for ref in named if ref.partition("/")[0] in cfg["repos"]), "")
    at_one = any(asks.name(run) == first and at_gate(run) for run in runs)
    return ("gate", first) if at_one and not question.get("multiSelect") else ("", "")


def options_of(question: dict[str, Any]) -> list[dict[str, Any]]:
    found = question.get("options")
    return [fields(one) for one in found] if isinstance(found, list) else []


def lacks(question: dict[str, Any], lines: list[str], options: list[tuple[str, str, str]]) -> bool:
    """Whether a question leaves out a line workshop gave, or offers other options than these. `Not now` may join them. The gain and cost of an option can be in its description or in the question."""
    text = str(question.get("question", ""))
    said = {flat(line) for line in text.splitlines()}
    offered = {unmarked(one.get("label")): flat(one.get("description", "")) for one in options_of(question)}
    ours = [next((name for name in (label, whole) if name in offered and (name == whole or gain in offered[name] or gain in flat(text))), None) for whole, label, gain in options]
    return bool(question.get("multiSelect")) or not set(lines) <= said or None in ours or bool(set(offered) - {*ours, NOT_NOW})


def should_say(lines: list[str], options: list[tuple[str, str, str]], more: str = "") -> str:
    listed = "\n".join(f"- `{label}`" + (f", described as: {gain}" if gain else "") for _, label, gain in options)
    return "\n".join(["", *lines, *([more] if more else []), "Its options:", listed, *([] if NOT_NOW in {label for _, label, _ in options} else [f"- `{NOT_NOW}`, where there is room for it"])])


def check_work_item(engine: Engine, cfg: dict[str, Any], ref: str, questions: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """What the box should say where it doesn't, or nothing, and what to note of each question."""
    name, _, key = ref.partition("/")
    facts = work_item_facts(engine, cfg, ref)
    lines = [facts["title"], facts["rated"], f"Waits on: {waits_on(cfg, name, key)}.", f"Clashes with: {clashes(engine, cfg, name, key)}."]
    options = [(f"Queue {ref}",) * 2 + ("",), (NOT_NOW, NOT_NOW, "")]
    if len(questions) > 1 or lacks(questions[0], lines, options):
        return should_say(lines, options, "Then a line that starts `Changes:`, on what the work item changes."), []
    return "", [facts | {"kind": "ticket", "ref": ref, "question": questions[0]["question"]}]


def check_gate(engine: Engine, cfg: dict[str, Any], ref: str, questions: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    run = engine.store.find(ref)
    one = gate_row(engine, run)
    facts = gate_facts(engine, cfg, run, one)
    cards = gate_cards(one)
    if not 0 < len(cards) <= 4 or not all(card.options for card in cards):
        return f"\n{facts['title']}\nA box can't hold this gate, as its card gives it {len(cards)} questions or no option. Talk it through with `workshop talk {ref}`.", []
    merges = any(command == "merge-listed" for card in one.cards for _, command, _ in card.options)
    texts = []
    for card in cards:
        shown = labelled(card)
        typed = [f"Type it to pick it: {whole}" for whole, _, _ in shown[4:]]  # a question takes four options
        texts.append(([facts["title"], facts["rated"], card.ask, *card.why_now, flat(one.holds_up), *([NO_MERGE] if merges else []), *typed], shown[:4]))
    if len(questions) != len(cards) or any(lacks(question, *text) for question, text in zip(questions, texts)):
        return "\n".join(should_say(*text) for text in texts), []
    return "", [facts | {"kind": "gate", "ref": ref, "question": question["question"]} for question in questions]


def before(engine: Engine, cfg: dict[str, Any], event: dict[str, Any]) -> tuple[int, str]:
    """The exit code and the refusal, if any. Notes the id of a call that holds a work item or a gate and may open."""
    call = fields(event.get("tool_input"))
    given = call.get("questions")
    questions = [fields(one) for one in given] if isinstance(given, list) else []
    blocks = cfg.get("lead", {}).get("block_questions", True)
    if not blocks and not questions:
        return 0, ""
    try:
        runs = engine.store.all()
        live = [f"{run.repo}/{run.key}" for run in runs if run.stands == "working"]
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as failed:
        print(f"workshop question-guard: the runs can't be read, so the dialog goes through: {failed}", file=sys.stderr)
        return 1, ""  # any exit but 2 lets the dialog through
    about = [boxed(cfg, runs, question) for question in questions]
    if live and blocks and ("", "") in (about or [("", "")]):
        return 0, f"Refused: a dialog stops this chat until the person answers, and these runs are live: {', '.join(live)}. Put the decision on the list with `workshop ask <file>` and carry on."
    if not any(kind for kind, _ in about):
        return 0, ""
    if "answers" in call:
        return 0, "Refused: only the person answers this box. Open it again with no `answers`."
    wrong, notes = [], []
    for kind, ref in dict.fromkeys(one for one in about if one[0]):
        try:
            bad, noting = (check_work_item if kind == "ticket" else check_gate)(engine, cfg, ref, [question for question, one in zip(questions, about) if one == (kind, ref)])
        except STOPS as failed:
            bad, noting = f"\nWorkshop can't read {ref}: {failed.args[0] if isinstance(failed, KeyError) and failed.args else failed}", []
        wrong += [bad] if bad else []
        notes += noting
    if wrong:
        return 0, "Refused: the box must say what workshop read. Give each line below a line of its own in the question, and open it again." + "\n".join(wrong)
    if not (file := noted(event.get("tool_use_id"))):
        print("workshop question-guard: the call has no id to tie a click to, so no click is saved", file=sys.stderr)
        return 1, ""
    folder = Path(engine.store.root) / GOES
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.json"):
        try:
            if time.time() - old.stat().st_mtime > 2 * LASTS:
                old.unlink()
        except FileNotFoundError:  # the other copy of this hook took it
            continue
    engine.store.write(file, {"boxes": notes})
    return 0, ""


# After the person answered


def times_out() -> bool:
    """Whether Claude Code may end a box by itself. Its docs name no field that marks such an answer."""
    try:
        managed = fields(json.loads(MANAGED.read_text(encoding="utf-8")))
    except FileNotFoundError:
        managed = {}
    return any(found.get("askUserQuestionTimeout") not in (None, "", "never", False) for found in (managed, fields(claude_settings())))


def answer_to(response: dict[str, Any], question: str) -> str:
    """The option or the words given to one question, or nothing."""
    said = next((said for asked, said in fields(response.get("answers")).items() if flat(asked) == flat(question)), "")
    said = said[0] if isinstance(said, list) and len(said) == 1 else said
    return said.strip() if isinstance(said, str) else ""


def picked(card: asks.Found, said: str) -> tuple[str, str, str]:
    """The option as shown, its command and its words, or the typed words with the command they go to. Raises where the words don't say which option they mean."""
    rows = [(label, whole, command, words) for (whole, label, _), (_, _, command, words) in zip(labelled(card), card.options)]
    for label, whole, command, words in rows:
        if asks.plain(unmarked(said)) in (asks.plain(label), asks.plain(whole)):
            return label, command, words
    names = {asks.plain(NOT_NOW), *(asks.plain(name) for label, whole, _, _ in rows for name in (label, whole))}
    if all(asks.plain(unmarked(part)) in names for part in said.split(", ")):
        raise ToolError("it names more than one option")
    if all(word.isdecimal() or word in asks.YES_WORDS for word in re.findall(r"\w+", said.casefold())):
        raise ToolError("a number or a yes doesn't say which option of the box it means, so ask the person to pick one")
    choice = asks.spelled(card, said)
    if choice == "talk":
        raise ToolError(f"it asks for a talk, so run `workshop talk {card.ref}`")
    if found := asks.option(card, choice):
        return found[1], found[2], found[3]
    return said, card.cards[0].command, said


def gate_click(engine: Engine, ref: str, boxes: list[dict[str, Any]], given: list[str]) -> dict[str, str]:
    """What the answers to a gate send, as one command. Raises where they send none."""
    if not all(given) or NOT_NOW in map(unmarked, given):
        raise ToolError("not every question got an answer that goes on")
    one = gate_row(engine, engine.store.find(ref))
    if (one.ident, card_hash(one)) != (boxes[0].get("stop"), boxes[0].get("card")):
        raise ToolError("it was already settled, or its question or options changed since the box opened")
    cards = gate_cards(one)
    chosen = [picked(card, said) for card, said in zip(cards, given)]
    if len(chosen) == 1:
        [(shown, command, words)] = chosen
        if command == cards[0].cards[0].command:
            command, words = stops.meant(engine, one.run, words)
            stops.change(engine, one.run, words, "") if command == "send-to" else None  # raises where the saved line would be refused
    else:
        command, words = joined(cards[0].cards[0].command, [(card.cards[0].asked, command, words) for card, (_, command, words) in zip(cards, chosen)])
        shown = "; ".join(label for label, _, _ in chosen)
    return {"command": command, "words": hide(words.strip()), "said": hide(shown)}


def line_of(click: dict[str, Any]) -> str:
    return shlex.join(["workshop", *spell(click["command"], click["ref"], click["words"])])


def after(engine: Engine, event: dict[str, Any]) -> list[str]:
    """Saves each click of a box the first hook noted, and says what it saved. The noted id goes first, so a hook that runs twice saves one."""
    file = noted(event.get("tool_use_id"))
    note = read_state(engine.store, file) if file else {}
    boxes = [box for box in map(fields, note.get("boxes") or []) if all(isinstance(box.get(key), str) for key in ("kind", "ref", "question", "title", "rated"))]
    if not boxes:
        return []
    try:
        (Path(engine.store.root) / file).unlink()
    except FileNotFoundError:
        return []
    response = fields(event.get("tool_response"))
    if response.get("afkTimeoutMs") or times_out():
        return ["Nothing was saved, as `askUserQuestionTimeout` lets Claude Code end a box by itself. Tell the person that setting must be off for a click to count."]
    said = []
    for kind, ref in dict.fromkeys((box["kind"], box["ref"]) for box in boxes):
        ours = [box for box in boxes if (box["kind"], box["ref"]) == (kind, ref)]
        given = [answer_to(response, box["question"]) for box in ours]
        target = file_of(kind, ref)
        try:
            if kind == "gate":
                click = gate_click(engine, ref, ours, given)
            elif unmarked(given[0]) == f"Queue {ref}":
                click = {"command": "queue", "words": "", "said": f"Queue {ref}"}
            else:
                raise ToolError("the person didn't pick it")
        except STOPS as why:
            (Path(engine.store.root) / target).unlink(missing_ok=True)  # a later no takes back a click not used yet
            said.append(f"Nothing was saved for {ref}: {why.args[0] if isinstance(why, KeyError) and why.args else why}.")
            continue
        entry = {"kind": kind, "ref": ref, "title": ours[0]["title"], "rated": ours[0]["rated"], "stop": ours[0].get("stop", ""), "card": ours[0].get("card", ""), "at": engine.clock(), "question": hide("\n".join(box["question"] for box in ours))} | click
        engine.store.write(target, entry)
        said.append(f"The person's click on {ref} is saved. Run `{line_of(entry)}` now.")
    return said


# When the Principal runs a command


def saved(engine: Engine, kind: str, ref: str) -> dict[str, Any]:
    """The click on this work item or gate, or nothing where there is none, it lapsed or it can't be read."""
    click = read_state(engine.store, file_of(kind, ref))
    at = click.get("at")
    sound = asks.sound(click, CLICK) and (click["kind"], click["ref"]) == (kind, ref) and isinstance(at, (int, float))
    return click if sound and 0 <= engine.clock() - at < LASTS else {}


def work_item_click(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> dict[str, Any]:
    """The click that queues this work item, where its title and rating are still what the box said."""
    ref = f"{name}/{key}"
    click = saved(engine, "ticket", ref)
    return click if click and work_item_facts(engine, cfg, ref).items() <= click.items() else {}


@contextmanager
def using(engine: Engine, clicks: list[dict[str, Any]]) -> Iterator[None]:
    """Marks each click as used before the act. They count again only where the act fails."""
    folder, moved = Path(engine.store.root), []
    try:
        for click in clicks:
            path = folder / file_of(click["kind"], click["ref"])
            used = path.with_name(f"used-{path.name}")
            try:
                os.rename(path, used)
            except FileNotFoundError:
                raise ToolError(f"The click on {click['ref']} was used already. Open the box again.") from None
            moved.append((path, used))
        yield
    except Exception:
        for path, used in moved:
            os.rename(used, path)
        raise
    for _, used in moved:
        used.unlink(missing_ok=True)


def to_the_box(ref: str) -> str:
    """The way on from each refusal of a gate in the Principal."""
    return f"Open a question box that names {ref} first in its text. Workshop then gives the lines and options it needs."


def needs_click(engine: Engine, run: Run) -> bool:
    return not engine.person and at_gate(run) and acting.in_lead_tab(engine.store.root)


def settle(engine: Engine, cfg: dict[str, Any], run: Run, command: str, words: str, act: Callable[[Run], Run]) -> Run:
    """Settles a gate. From the Principal it takes a click on this very command and these words."""
    if not needs_click(engine, run):
        return act(run)
    ref = asks.name(run)
    box = to_the_box(ref)
    if not (click := saved(engine, "gate", ref)):
        raise ToolError(f"{ref} waits at a gate, and only a click of the person settles it. {box}")
    if click["command"].partition(" ")[0] not in stops.FITS[stops.GATE]:
        raise ToolError(f"The click on {ref} holds a command that workshop has dropped, so that click doesn't count. {box}")
    if not gate_facts(engine, cfg, run, gate_row(engine, run)).items() <= click.items():
        raise ToolError(f"{ref} has changed since the person clicked, so that click doesn't count. {box}")
    if (command, hide(words.strip())) != (click["command"], click["words"]):
        raise ToolError(f"The person picked `{click['said']}` for {ref}, and this command sends something else. Run `{line_of(click)}`. For any other answer they click again. {box}")
    engine.principal = False  # the click holds what the person picked
    with using(engine, [click]):
        return act(run)


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> int | None:
    """Both hooks. With `answered` it is the one that runs after the box."""
    try:
        event = fields(json.loads(sys.stdin.read() or "{}"))
    except (OSError, ValueError) as failed:
        print(f"workshop question-guard: the call can't be read, so no click is saved: {failed}", file=sys.stderr)
        event = {}
    try:
        if argv[1:] == ["answered"]:
            if said := after(engine, event):
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "\n".join(said)}}))
            return None
        code, why = before(engine, cfg, event)
    except (OSError, ValueError, TypeError, AttributeError) as failed:
        print(f"workshop question-guard: no click is saved: {failed}", file=sys.stderr)
        return 1
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}))
    return code or None


COMMANDS = {"question-guard": Command("question-guard [answered]", 0, command, reads=True)}
