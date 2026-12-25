"""Who a merge is for, and what each repo lets workshop merge without a person: features/without_me.md."""

import itertools
import json
import os
import re
import shlex
import sys
from collections.abc import Mapping
from typing import Any

from . import acting
from .engine import STOPS, Engine, Park, ci_state
from .label_check import API_WRITES, REFUSED, labels_in, proven
from .launch import acts_of, prepare_source
from .pipeline import RISKS, SIZES
from .prs import review_base
from .shell import Offline, ToolError
from .store import Run
from .tools import LEAD_TAB


def by_person(command: str, via: str, environ: Mapping[str, str]) -> bool:
    """Whether a person ran this command: a key on the board, or a terminal that no Claude session runs in. Anything else, the tick included, counts as the lead."""
    if command in ("tick", "advance"):
        return False
    return via == "board" or not environ.get("CLAUDECODE") and sys.stdin is not None and sys.stdin.isatty()


def allowed(cfg: Mapping[str, Any], name: str, act: str) -> list[str]:
    return cfg["repos"][name].get("without_me", {}).get(act, [])


def rating(engine: Engine, cfg: dict[str, Any], name: str, work_items: dict[str, list[str]], began: str = "") -> tuple[str, str]:
    """The highest size and risk of these work items, given the labels of each, chosen at prepare or in the cell a run started with. Each is empty where a work item has none from a label or prepare."""
    source = prepare_source(cfg, name)
    start = set(began.split("-"))
    found = {"size": start & set(SIZES), "risk": start & set(RISKS)}
    for key, labels in work_items.items():
        ours = source.held(labels)
        for kind, prepared in (("size", engine.store.sized(name, key)), ("risk", engine.store.rated(name, key))):
            its = {*ours[kind], prepared} - {""}
            found[kind] = found[kind] | its if its and found[kind] is not None else None
    if not work_items:
        return "", ""
    return max(found["size"] or [""], key=("", *SIZES).index), max(found["risk"] or [""], key=("", *RISKS).index)


def cell_now(engine: Engine, cfg: dict[str, Any], name: str, work_items: dict[str, list[str]], began: str = "") -> str:
    """The cell of the work items a PR is for, or nothing where one of them has no size or no risk."""
    size, risk = rating(engine, cfg, name, work_items, began)
    return f"{size}-{risk}" if size and risk else ""


def risk_now(engine: Engine, cfg: dict[str, Any], name: str, run: Run) -> str:
    """The highest risk of the run's work item, from its labels, prepare and the cell of the run."""
    return rating(engine, cfg, name, {run.key: prepare_source(cfg, name).work_item.labels(run.key)}, run.cell)[1]


def pr_work_items(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> tuple[str, dict[str, list[str]], str]:
    """The key of the run that opened the PR, the labels of its work items and the cell it began in. With no such run, no key, and the work items GitHub says the PR closes."""
    if run := next((run for run in engine.store.all() if run.pr == url and not (run.on_a_pr or run.solo or run.independent)), None):
        return run.key, {run.key: prepare_source(cfg, name).work_item.labels(run.key)}, run.cell
    return "", engine.tools.closes(url), ""


def pr_cell(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> tuple[str, str]:
    """What the PR is for, in words, and its cell."""
    key, work_items, began = pr_work_items(engine, cfg, name, url)
    return key or f"{url} closes {' and '.join(work_items) or 'no work item'}, which", cell_now(engine, cfg, name, work_items, began)


def landing(engine: Engine, url: str) -> list[str]:
    """The open PRs a merge of this one lands, the foot of its stack first."""
    return [*(layer["html_url"] for layer in engine.tools.open_below(url)), url]


def merge_check(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> tuple[str, list[str]]:
    """Why this PR can't merge without a person, or nothing where the repo allows it, and the cell of each PR that would land with it."""
    if not (listed := allowed(cfg, name, "merge")):
        return f"repos.{name}.without_me allows no merge", []
    if "merge" not in acts_of(cfg):
        return "`[lead] act` leaves out merge", []
    cells = []
    for layer in landing(engine, url):
        what, cell = pr_cell(engine, cfg, name, layer)
        if not cell:
            return f"{what} has no size or no risk", []
        if cell not in listed:
            return f"{what} is {cell}, which repos.{name}.without_me.merge leaves out", []
        cells.append(cell)
    return "", cells


def merge_refusal(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> str:
    return merge_check(engine, cfg, name, url)[0]


def not_ready(engine: Engine, url: str, admin: bool, drafts: bool = False) -> str:
    """What a merge with no person still waits for: a review that asks for changes, one the branch rules ask for unless `admin` skips it, and whatever would stop a layer below it. With drafts, one of those can be a draft, as the tick marks it ready."""
    states = {layer: engine.tools.pr_state(layer, fresh=True) for layer in landing(engine, url)}
    for layer, pr in states.items():
        if pr["reviewDecision"] == "CHANGES_REQUESTED" or engine.tools.blockers(layer):
            return f"{layer} has changes requested"
        if layer == url:
            continue
        if pr["isDraft"] and not drafts:
            return f"{layer} is a draft"
        if ci_state(engine.tools.checks(layer)[1]) == "failed":
            return f"{layer} has checks failed"
        if engine.tools.open_threads(layer):
            return f"{layer} has an open thread"
    if admin or not (missing := [layer for layer, pr in states.items() if pr["reviewDecision"] != "APPROVED"]):
        return ""
    if any(states[layer]["reviewDecision"] for layer in missing):
        return f"{missing[0]} isn't approved"
    base = review_base(engine.tools, url, states[url]["baseRefName"], len(states) > 1)
    try:
        return f"{missing[0]} isn't approved" if engine.tools.review_asked(url, base) else ""
    except Offline:
        raise
    except STOPS as failed:
        return f"workshop can't read whether {base} asks for a review: {failed}"


def alone(engine: Engine, pending: dict[str, Any] | None) -> bool:
    """Whether no person's go covers this code: none gave one, or theirs was for the code before a conflict fix."""
    return not engine.person and not (pending and not pending.get("lead") and not pending.get("fixed"))


def skips_review(engine: Engine, cfg: dict[str, Any], name: str, url: str, pending: dict[str, Any] | None) -> bool:
    """Whether the merge uses the admin override. Raises where it needs a person and has none."""
    if not alone(engine, pending):
        return cfg["repos"][name].get("merge") == "admin"
    why, cells = merge_check(engine, cfg, name, url)
    if why:
        raise ToolError(f"{url} waits for you: {why}. Press M on the board, or run workshop merge in your own terminal.")
    return set(cells) <= set(allowed(cfg, name, "admin"))


DUE, RUNNING = "its second AI review is due", "its second AI review is running"
NO_VERDICT = "no verdict came from its second AI review of this commit"
GAVE_NONE, NOT_ENDED = "its second AI review gave no verdict", "its second AI review hasn't ended"
SOMEONE_ELSE, NONE_PASSED = "someone else pushed to it, and no AI review passed on that commit", "no AI review passed on this commit"
UNREVIEWED = (SOMEONE_ELSE, NONE_PASSED, NO_VERDICT, GAVE_NONE)  # left to the person, as no AI review counts at the head


def reply_pushes(history: list[dict[str, Any]], name: str, url: str) -> list[str]:
    """The heads that reply runs on the PR pushed, oldest first."""
    key = f"reply-{url.rstrip('/').rsplit('/', 1)[-1]}"
    return [e["commit"] for e in history if e["type"] == "pushed" and (e["repo"], e["key"]) == (name, key) and "commit" in e]


def review_hold(engine: Engine, name: str, url: str, cell: str, head: str, now: str, left: str, checked: bool = False) -> str:
    """Why the reviews hold a merge the tick starts: features/land.md. head is the commit reviewed, now the one an update left and left the one the run pushed."""
    history = [e for e in engine.store.history() if e["repo"] == name]
    said = [e["verdict"] for e in history if e["type"] == "independent_verdict" and e.get("head") in (head, now)]
    if said[-1:] == ["CHANGES_NEEDED"]:
        return "a second AI review of this commit asks for changes"
    runs = [r for r in engine.store.all() if r.repo == name and r.pr == url]
    by_hand = any(e["type"] == "overridden" and e.get("step") == "ai-review" and e["key"] in {r.key for r in runs} for e in history)
    whole = [r for r in runs if not (r.replying or r.fixing)]  # those two review only their own commits
    reviewed = said[-1:] == ["PASS"] or any(r.passed.get("ai-review", ["", ""])[1] == head for r in whole)
    if cell.endswith("-low") and head != left and not (checked or reviewed or by_hand) and head in reply_pushes(history, name, url):
        if not (owner := next((r for r in runs if r.review_head == head), None)):
            return DUE
        review = engine.store.load(name, owner.reviewed_by) if engine.store.exists(name, owner.reviewed_by) else None
        return RUNNING if review and review.stands == "working" else NO_VERDICT
    for run in runs:
        if run.wants_review and (run.reviewed_by or not checked):
            other = engine.store.load(name, run.reviewed_by) if run.reviewed_by and engine.store.exists(name, run.reviewed_by) else None
            if not run.reviewed_by or other and other.landed in ("", "dropped") and not any(e["type"] == "independent_verdict" and e["key"] == other.key for e in history):
                return GAVE_NONE if other and other.landed else NOT_ENDED
    if by_hand:
        return "its ai-review was passed by hand"
    if not (reviewed or cell.endswith("-low") and head == left):
        return SOMEONE_ELSE if cell.endswith("-low") else NONE_PASSED
    if said[-1:] != ["PASS"] and engine.unread_fix(runs, history):
        return "an agent worked on a conflict, and no AI review has passed since"
    return ""


def off_list(engine: Engine, cfg: dict[str, Any], name: str, keys: list[str], given: tuple[str, ...] = (), it: str = "") -> str:
    """Why `without_me.queue` leaves out one of these work items, or nothing. Each is rated alone, as the list needn't hold the highest of their sizes and risks."""
    if not (cells := allowed(cfg, name, "queue")):
        return f"repos.{name}.without_me allows no queueing"
    source = prepare_source(cfg, name)
    for key in keys:
        which = "it" if key == it else key
        if not (cell := cell_now(engine, cfg, name, {key: [*source.work_item.labels(key), *given]})):
            return f"{which} has no size or no risk"
        if cell not in cells:
            return f"{which} is {cell}, which repos.{name}.without_me.queue leaves out"
    return ""


def queue_refusal(engine: Engine, cfg: dict[str, Any], name: str, key: str, size: str = "", risk: str = "", keys: tuple[str, ...] = ()) -> str:
    """Why the Principal can't queue this work item or start one that isn't queued, or nothing."""
    if engine.person:
        return ""
    source = prepare_source(cfg, name)
    given = tuple(label for label in (size and source._size_label(size), risk and source._risk_label(risk)) if label)
    if not (why := off_list(engine, cfg, name, list(keys or (key,)), given, key)):
        return ""
    if acting.in_lead_tab(engine.store.root):
        waiting = [f"{name}/{one}" for one in keys or (key,) if off_list(engine, cfg, name, [one], given)]
        return f"{key} waits for a click of the person: {why}. Open a question box now, with one question for each of these: {', '.join(waiting)}. The options are `Queue {waiting[0]}`, by its own name, and `Not now`. Workshop then gives the lines it needs."
    press = "Press Q on its card on the Backlog tab" if "designed" in source.stages(key) else "Press p on the Backlog tab"
    return f"{key} waits for you: {why}. {press}, or add the delivery label yourself."


def start_check(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> None:
    """A start needs no queue, so the Principal may start what is in it, what already ran and what it may queue."""
    if engine.person or engine.store.exists(name, key) or key in prepare_source(cfg, name).queued():
        return
    if why := queue_refusal(engine, cfg, name, key):
        raise Park(why)


QUOTES = re.compile(r"""["'\\]""")
FLAGS = r"(?:\s+-\S+(?:\s+[^-\s]\S*)?)*\s+"  # those between two words of a command
WRITES = re.compile(r"\b(?:issue|pr)\b(?:.*\b(?:create|new|edit)\b|\s+\S*[$`{])", re.S)
LABELS = re.compile(r"(?:--(?:add-)?label(?![\w-])|(?<!\S)-[a-z]*l)[=\s]*(.*?)(?=\s-|[;|&\n()<>]|$)", re.S)
PLAIN = re.compile(r"[\w\s,.:/#+-]*[^\W_][\w\s,.:/#+-]*")
TEXTS = re.compile(r"""(?<!\S)(?:--(?:title|body)|-[tb])[\s=]*(?:"(?:\\.|[^"\\])*"|'[^']*')""")
RENAMES = re.compile(rf"\bgh{FLAGS}label{FLAGS}(?:edit\b|clone\b|\S*[$`{{])")
BY_PATH = re.compile(r"/gh(?![\w.-])|\bgh\.exe\b")  # the stand-in never sees such a call


def adds_label(command: str, labels: set[str], final: bool = False) -> bool:
    """Whether a Bash command puts a delivery label on a work item through `gh`. One that can't be read plainly counts, such as one with a variable outside its title and body. With `final`, the check on the words `gh` gets judges those."""
    text = QUOTES.sub("", command.lower())
    if not re.search(r"\bgh\b", text):
        return False
    if RENAMES.search(text) or API_WRITES.search(text) and "label" in text:
        return True
    if not WRITES.search(text):
        return False
    final = final and not BY_PATH.search(text)
    bare = WRITES.search(QUOTES.sub("", TEXTS.sub(" ", command.lower())))
    if not final and bare and re.search(r"[$`{]", bare.string[bare.start():]):  # what the shell puts there could be a flag
        return True
    return any(not (final or PLAIN.fullmatch(value)) or labels & set(re.split(r"[,\s]+", value)) for value in LABELS.findall(text))


TYPES = {"agent": ("send-keys", "prompt"), "pane": ("run", "send")}  # each herdr command that types into a pane


def drives_itself(command: str, environ: Mapping[str, str], name: str) -> bool:
    """Whether a command types into the pane it runs in, where a key could answer the person's box."""
    mine = {environ.get("HERDR_PANE_ID", ""), "$HERDR_PANE_ID", "${HERDR_PANE_ID}", name} - {""}
    lexer = shlex.shlex(command.replace("\\\n", " "), posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    try:
        words = list(lexer)
    except ValueError:  # an open quote, such as in a here-document
        words = QUOTES.sub("", command).split()
    for at, word in enumerate(words):
        if " " in word and "herdr" in word and word != command and drives_itself(word, environ, name):  # behind a shell
            return True
        if word.rpartition("/")[2] != "herdr":
            continue
        rest = list(itertools.takewhile(lambda one: not set(one) <= set(";&|()\n"), words[at + 1:]))
        verbs = [n for noun, kinds in TYPES.items() if noun in rest for n, one in enumerate(rest) if n > rest.index(noun) and one.startswith(kinds)]
        if verbs and any(one.rpartition("=")[2] in mine for one in rest):
            return True
    return False


def label_guard(stdin: str, cfg: Mapping[str, Any]) -> str:
    """The PreToolUse hook of the Principal. A deny rule can't do this, as GitHub reads a label in any case and `gh` takes it in many forms."""
    event = json.loads(stdin or "{}")
    command = (event.get("tool_input") or {}).get("command", "")
    if drives_itself(command, os.environ, str(cfg.get("lead", {}).get("name", LEAD_TAB))):
        return "Refused: this types into your own pane, where a key could answer a box that only the person answers."
    final = proven(str(event.get("session_id", "")))
    if not adds_label(command, labels_in(cfg), final):
        return ""
    return REFUSED if final else f"{REFUSED} Write any other `gh issue` or `gh pr` command with no variable outside its title and body."
