"""Every open decision as one numbered list: features/asks.md."""

import fcntl
import json
import re
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import followups, stops, workstreams
from ..backlog import SNAPSHOT
from ..boardview import APPLY, ASK_AGAIN, DONE_HOURS, LISTED, YOUR_MOVE, Row, Standing, ago, doing, heading, moved_at, name, next_move, number_of, rank, red_advice
from ..card import RECOMMENDED, bare, joined, parse, spell
from ..engine import Engine, Park
from ..engine_base import DROPPED, LANDED, MERGES, MERGING, WORK_ITEM_CLOSED, at_gate, listed_prs
from ..events import NAME, NUMBER, Event, Field
from ..finishing import here
from ..launch import repo_of
from ..merging import saved_landing
from ..pipeline import PipelineError
from ..shell import ToolError
from ..stopcards import APPLY_EDIT, DROP_IT, SEND_BACK, TALK, TALK_ROW, Ask, cards, numbered
from ..store import Run, Store, now, read_state, stamp
from ..without_me import merge_refusal
from . import Command, second_check

STATE, LOCK = "asks.json", "asks.lock"
QUEUE_ROW = "queue|"  # what starts the ident of a question on the queue
TOP = 999
YOUR_REVIEW_KEY, MERGE_KEY, ANSWER_KEY = "prefix+shift+u", "M", "a"
RUN_ANSWERS = ("approve", "send-to", "answer", "retry", "rethink", "override", "drop", "merge-listed", "published", APPLY_EDIT)
ANSWERING = (*RUN_ANSWERS, "merge", "follow-ups", "finish")  # every command besides `decide` that can answer a listed decision
NAMED = re.compile(r"[\w.-]+/[\w.:-]+")
LINK = re.compile(r"https?://\S+")
FOLLOW_ASK = "File a follow-up work item: "
HOLDS = re.compile(r"^[-*\s]*\**Holds up:[ \t*]*([^\s*].*)$", re.MULTILINE)
UNREADABLE = (Park, PipelineError, ToolError, AttributeError, KeyError, IndexError, OSError, TypeError, ValueError)
CLEAR_YES = frozenset("accept accepted agree agreed approve approved confirm confirmed lgtm ok okay y yeah yep yes yup".split())  # one of these first is a yes, whatever follows
YES_WORDS = frozenset("all accept accepted agree agreed ahead approve approved as confirm confirmed correct do fine for go good great is it lgtm looks ok okay option please proceed recommendation right ship sounds sure that the this with works y yeah yep yes yup".split())
YES_PHRASES = frozenset(("go with your recommendation", "i'm happy with it", "let's do it", "looks good to me", "perfect", "sounds good to me", "start it", "that works for me", "that's fine"))
TO_DO = {  # by the word of a PR's row: the kind, what is asked, and the key or command that does it
    "fix": ("fix", "Fix the failing checks on #{number}, {title}?", "Press a on it on the board, or run `workshop fix-ci {url}`."),
    "respond": ("respond", "Respond to the review of #{number}, {title}?", "Press a on it on the board, or run `workshop reply {url}`."),
    "review": ("review", "Review #{number}, {title}?", "Press a on it on the board, or run `workshop pr {url}`."),
    "draft": ("ready", "Take #{number}, {title}, out of draft?", "Run `gh pr ready {url}`."),
}
DRAFT = {"number": int} | dict.fromkeys(("state", "repo", "key", "title", "problem", "fix"), str)
CARD = {"ask": str, "why_now": list, "options": list, "picked": (int, type(None)), "why": str, "holds_up": str}


@dataclass
class Found:
    ident: str  # which decision this is, so it keeps its number while it waits
    kind: str
    ask: str
    ref: str = ""
    why_now: list[str] = field(default_factory=list)
    options: list[tuple[int, str, str, str]] = field(default_factory=list)  # number, text, command and words
    picked: int | None = None
    why: str = ""
    holds_up: str = ""
    since: str = ""
    order: tuple[bool, int] = (False, 0)  # snoozed and its place in Needs you
    holds: list[str] = field(default_factory=list)  # where its count starts, then each work item it holds up
    place: int = 0  # on the list, from 1
    repo: str = "workshop"
    key: str = "asks"
    cards: list[Ask] = field(default_factory=list)
    run: Run | None = None
    url: str = ""
    head: str = ""
    number: int = 0
    choice: str = ""
    your_key: str = ""
    names: list[str] = field(default_factory=list)  # the PRs whose row on the board has its number
    to_do: str = ""  # the key or command for one that `decide` can't answer

    def entry(self) -> dict[str, Any]:
        return {"number": self.number, "kind": self.kind, "ref": self.ref, "ask": self.ask, "why_now": self.why_now, "options": [{"number": n, "text": text} for n, text, _, _ in self.options], "recommendation": {"option": self.picked, "why": self.why}, "holds_up": self.holds_up, "holds": self.holds, "since": self.since, "choice": self.choice, "your_key": self.your_key}


def sound(entry: object, kinds: dict[str, Any]) -> bool:
    """The guard on an entry of a state file: one that fails it is skipped, and the rest still shows."""
    return isinstance(entry, dict) and all(key in entry and isinstance(entry[key], kind) for key, kind in kinds.items())


def sound_row(row: object) -> bool:
    if not sound(row, {"number": int}):
        return False
    if "card" not in row:
        return True
    return sound(row["card"], CARD) and all(isinstance(o, list) and len(o) == 2 for o in row["card"]["options"])


def dated(value: object) -> bool:
    try:
        stamp(value)
    except UNREADABLE:
        return False
    return True


def entries(engine: Engine, file: str) -> dict[str, Any]:
    return {key: entry for key, entry in read_state(engine.store, file).items() if sound(entry, {})}


def listed(folder: Path) -> list[str]:
    """The run's agent writes this file, so it can hold anything."""
    try:
        return listed_prs(folder)
    except (OSError, ValueError):
        return []


@contextmanager
def locked_state(engine: Engine) -> Iterator[dict[str, Any]]:
    """Its own lock, as `needs-you` never waits for workshop's. Written only where it changed."""
    with (Path(engine.store.root) / LOCK).open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        state = read_state(engine.store, STATE)
        before = json.dumps(state, sort_keys=True)
        rows = state.get("rows")
        state["rows"] = {ident: row for ident, row in rows.items() if sound_row(row)} if isinstance(rows, dict) else {}
        for row in state["rows"].values():
            row["since"] = row["since"] if dated(row.get("since")) else now()
        if "merged" in state:
            merged = state["merged"]
            state["merged"] = [url for url in merged if isinstance(url, str)] if isinstance(merged, list) else []
        state["next"] = state["next"] if isinstance(state.get("next"), int) else 1
        yield state
        if json.dumps(state, sort_keys=True) != before and (state["rows"] or state.get("queue") or before != "{}"):
            engine.store.write(STATE, state)


def give_number(state: dict[str, Any]) -> int:
    used = {row["number"] for row in state["rows"].values()}
    number = state["next"]
    while number in used:
        number = number % TOP + 1
    state["next"] = number % TOP + 1
    return number


def listing(engine: Engine, cfg: dict[str, Any], seen: tuple[Standing, list[Run], list[dict[str, Any]]] | None = None) -> list[Found]:
    """Every open decision, in the order that unblocks most, each with its number. `seen` is what the board has read already. That can be old, so it takes no number away."""
    from . import gate_pick  # here, as that file loads this one

    with locked_state(engine) as state:
        runs = seen[1] if seen else engine.store.all()
        lead = [lead_row(ident, row) for ident, row in state["rows"].items() if "card" in row]
        found = [*gather(engine, cfg, set(state.get("merged", [])), seen), *gate_pick.queue_rows(engine, state, runs, bool(seen)), *lead]
        rows = state["rows"]
        for one in found:
            one.since = one.since or rows.get(one.ident, {}).get("since") or now()
        count_held(engine, cfg, found, runs)
        found.sort(key=lambda one: (one.order[0], -len(one.holds), one.order[1], one.since))
        state["rows"] = rows if seen else {one.ident: rows[one.ident] for one in found if one.ident in rows}
        for place, one in enumerate(found, 1):
            one.place = place
            row = state["rows"].get(one.ident) or state["rows"].setdefault(one.ident, {"number": give_number(state), "since": one.since})
            one.number = row["number"]
            one.choice, one.your_key = row.get("choice", ""), row.get("your_key", "")
    return found


def named_in(holds_up: str) -> set[str]:
    return {ref.rstrip(".:") for ref in NAMED.findall(holds_up)}


def question(store: Store, number: str) -> str:
    """Which open question of no run has this number, from the Principal or on the queue, or nothing. Read with no lock, as in `held_up`."""
    rows = read_state(store, STATE).get("rows")
    return next((ident for ident, row in (rows.items() if isinstance(rows, dict) else ()) if sound_row(row) and ("card" in row or ident.startswith(QUEUE_ROW)) and str(row["number"]) == number), "")


def held_up(store: Store) -> set[str]:
    """The runs that an open question from the Principal names. Read with no lock, so a tick never waits or writes."""
    rows = read_state(store, STATE).get("rows")
    return {ref for row in (rows.values() if isinstance(rows, dict) else ()) if sound_row(row) and "card" in row for ref in named_in(row["card"]["holds_up"])}


def open_question(store: Store) -> bool:
    """Whether a question from `workshop ask` is open. Unlike `held_up`, a file that can't be read raises, as it can't tell there is none."""
    rows = store.read(STATE).get("rows", {})
    if not all(map(sound_row, rows.values())):
        raise ValueError(f"{STATE} has a row of the wrong shape")
    return any("card" in row for row in rows.values())


def lead_row(ident: str, row: dict[str, Any]) -> Found:
    card = row["card"]
    named = sorted(named_in(LINK.sub("", card["holds_up"])))
    return Found(ident, "lead", card["ask"], why_now=card["why_now"], options=[(n, text, "", "") for n, text in card["options"]], picked=card["picked"], why=card["why"], holds_up=card["holds_up"], since=row["since"], order=(False, rank("decide")), holds=named)


def behind(runs: list[Run], repo: str, first: str) -> list[str]:
    """The runs that wait on this one, through a file hold or from above it in a stack, however many layers up."""
    seen, queue = {first}, [first]
    while queue:
        key = queue.pop(0)
        for run in runs:
            if run.repo == repo and run.key not in seen and not run.landed and key in (run.below, run.waits_on if run.on_hold else ""):
                seen.add(run.key)
                queue.append(run.key)
    return sorted(f"{repo}/{key}" for key in seen - {first})


def held_by(runs: list[Run], after: dict[str, list[str]], work_items: dict[str, str], gone: set[str], starts: list[str]) -> list[str]:
    """Each work item that can't move until those in `starts` do: features/asks.md. A loop of waits ends, as each name is read once."""
    started = {work_items[name(run)] for run in runs if not run.preparing}
    seen: set[str] = set()
    held: set[str] = set()
    queue = list(starts)
    while queue:
        ref = queue.pop()
        work_item = work_items.get(ref, ref)
        if ref in seen or work_item in gone:
            continue
        seen.add(ref)
        held.add(work_item)
        repo, _, key = ref.partition("/")
        queue += [work_item, *behind(runs, repo, key), *(part for part in after.get(work_item, []) if part not in started)]
    return sorted(held)


def count_held(engine: Engine, cfg: dict[str, Any], found: list[Found], runs: list[Run]) -> None:
    """Turns where each decision's count starts into the work items it holds up."""
    delivered = {run.pr: f"{run.repo}/{run.work_item}" for run in runs if run.pr and not run.on_a_pr}
    work_items = {name(run): delivered.get(run.pr if run.on_a_pr else "", f"{run.repo}/{run.work_item}") for run in runs}
    ended = {p["url"] for p in read_state(engine.store, SNAPSHOT).get("prs", {}).get("items", []) if p.get("state") in ("merged", "closed")} | set(read_state(engine.store, LANDED))
    gone = {work_items[name(run)] for run in runs if not run.preparing and (run.pr in ended or not run.on_a_pr and (run.landed in ("merged", "closed") or run.merged_by or run.reason == WORK_ITEM_CLOSED))}
    repos = set(cfg.get("repos", {})) | {run.repo for run in runs}
    after = workstreams.after(engine.store)
    for one in found:
        starts = [ref for ref in one.holds if ref.partition("/")[0] in repos] if one.kind == "lead" else one.holds
        one.holds = held_by(runs, after, work_items, gone, starts)


def said_holding(waiting: list[str], what: str) -> str:
    return f"{', '.join(waiting)} {'waits' if len(waiting) == 1 else 'wait'} on this." if waiting else f"Only this {what} waits."


def to_do(row: Row, runs: list[Run]) -> Found | None:
    """A row that a key or a command clears, and no answer does: a red base, or a PR with no run waiting on you."""
    asked = row.pr and row.pr["move"] == "you" and row.word in TO_DO and not any(heading(run) == "Needs you" for run in row.people)
    if not (row.red or asked):
        return None
    url, number = row.url, number_of(row.url)
    waiting = sorted({ref for run in runs if run.pr == url for ref in behind(runs, run.repo, run.key)})
    starts = [*(name(run) for run in runs if run.pr == url and not run.on_a_pr), *waiting]
    order = (row.group != "Needs you", rank(row.word))
    if row.red:
        way = "Press enter on it on the board to read what lifts it."
        return Found(f"red|{url}|{row.red['commit']}", "red", f"{row.red['branch']} is red since #{number}. Fix it?", ref=url, why_now=[red_advice(row.red)], holds_up=f"Every merge into {row.red['branch']} waits on this.", since=row.since, order=order, holds=starts, repo=row.red["repo"], names=[url], to_do=way)
    kind, ask, way = TO_DO[row.word]
    way = way.replace("workshop reply", "workshop rerequest" if row.pr["state"] == ASK_AGAIN else "workshop reply").format(url=url)
    return Found(f"todo|{url}|{kind}", kind, ask.format(number=number, title=row.pr["title"]), ref=url, why_now=[next_move(row.pr, None, "") or way], holds_up=said_holding(waiting, "PR"), since=row.since, order=order, holds=starts, repo=row.pr["repo"], names=[url], to_do=way)


def gather(engine: Engine, cfg: dict[str, Any], merged: set[str], seen: tuple[Standing, list[Run], list[dict[str, Any]]] | None = None) -> list[Found]:
    """What waits on you by the files alone. The questions from the Principal are kept apart."""
    standing, runs, events = seen or (Standing.of(engine.store, engine.reviewable, time.time(), cfg.get("done_hours", DONE_HOURS), saved_landing(engine.store, cfg)), engine.store.all(), engine.store.history())
    landed, dropped = (read_state(engine.store, file) for file in (LANDED, DROPPED))
    merging = entries(engine, MERGING)
    found: list[Found] = []
    covered: set[str] = set()  # PRs a run's row stands for, unless your go on one was dropped
    shown: set[str] = set()  # PRs a run's row names, so they get no row of their own
    for row in standing.rows:
        if row.group not in LISTED:
            continue
        if one := to_do(row, runs):
            found.append(one)
            shown.add(row.url)  # one decision for each PR: features/asks.md
            if row.url in dropped:
                one.why_now.append(f"Your go on #{number_of(row.url)} was dropped: {dropped[row.url]['why']}")
        for run in row.people:
            if heading(run) != "Needs you":
                continue
            covered.add(run.pr)
            folder = engine.store.files(run)
            if (folder / MERGES).exists() and (urls := listed(folder)) and any(merging.get(url, {}).get("run") == name(run) for url in urls):
                continue  # your go is given, and one of them still waits for checks
            one = run_row(engine, run, events, runs, row.group != "Needs you")
            names = set(listed(folder)) if any(command == "merge-listed" for card in one.cards for _, command, _ in card.options) else set()
            names |= {run.pr} if one.kind == "draft" else set()
            one.why_now += [f"Your go on #{url.rsplit('/', 1)[-1]} was dropped: {dropped[url]['why']}" for url in sorted(names & set(dropped))]
            one.names = sorted(names)
            shown |= names
            found.append(one)
    prs = {p["url"]: p for p in read_state(engine.store, SNAPSHOT).get("prs", {}).get("items", [])}
    ready = {url for url, pr in prs.items() if pr["mine"] and pr["move"] != "done" and YOUR_MOVE.get(pr["state"]) == "merge"}
    on_board = {row.url for row in standing.rows if row.group in ("Needs you", "Snoozed")}
    over = {run.pr for run in runs if run.merged_by}  # a merged PR soon leaves the snapshot
    left = {url: why for url in {*prs, *on_board} - over if url not in dropped and prs.get(url, {}).get("move") != "done" and (why := standing.landing.left(url))}
    for url in sorted(ready | set(dropped) | set(left)):
        pr = prs.get(url, {})
        working = any(run.pr == url and run.stands == "working" for run in runs)
        if url in shown or (url in covered and url not in dropped) or (url in merging and url not in left) or url in merged or (url not in dropped and (working or url in landed)):
            continue
        waiting = sorted({ref for run in runs if run.pr == url for ref in behind(runs, run.repo, run.key)})
        starts = [*(name(run) for run in runs if run.pr == url and not run.on_a_pr), *waiting]
        number = url.rsplit("/", 1)[-1]
        repo, head = pr.get("repo") or url.split("/pull/")[0].rsplit("/", 1)[-1], pr.get("head", "")
        made = next((run.repo for run in runs if run.pr == url and not run.on_a_pr), "") or configured(cfg, url, repo)
        barred = "" if url in left or url in dropped else second_check.bars(engine, cfg, made, url, head)
        why = dropped[url]["why"] if url in dropped else left.get(url) or (f"Workshop holds it: {barred}." if barred else "It's ready to merge.")
        ask = f"Your go on #{number} was dropped. Merge it?" if url in dropped else f"Workshop won't merge #{number}. Merge it?" if url in left else f"Merge #{number}, {pr['title']}?"
        snoozed = any(row.key == url and row.group not in ("Needs you", "With people") for row in standing.rows)
        ident = f"pr|{url}|dropped|{pr.get('head', '')}|{why}" if url in dropped else f"pr|{url}|left|{pr.get('head', '')}|{why}" if url in left else f"pr|{url}|merge|{pr.get('head', '')}"
        advised = bool(head) and not (barred or url in left or url in dropped)
        options = [(1, "Merge it", "merge", head)] if head else []
        found.append(Found(ident, "merge", ask, ref=url, why_now=[why], options=options, picked=1 if advised else None, why=why if advised else "", holds_up=said_holding(waiting, "PR"), since=pr.get("since") or pr.get("updated", ""), order=(snoozed, rank("merge")), holds=starts, repo=repo, key="merge", url=url, head=head, names=[url]))
    drafts = followups.drafts_of(read_state(engine.store, followups.STATE))
    for draft in (d for d in (drafts if isinstance(drafts, list) else []) if sound(d, DRAFT) and d["state"] == "waiting"):
        ref = f"{draft['repo']}/{draft['key']}"
        found.append(Found(f"follow|{draft['number']}", "draft", f"{FOLLOW_ASK}{draft['title']}?", ref=ref, why_now=[draft["problem"], f"Fix: {draft['fix']}"], options=[(1, "File it", "file", str(draft["number"])), (2, "Skip it", "skip", str(draft["number"]))], holds_up="Only this draft waits.", order=(False, rank("check")), repo=draft["repo"], key=draft["key"]))
    return found


def configured(cfg: dict[str, Any], url: str, repo: str) -> str:
    """The name the config gives the repo of a PR, which can differ from repo, its name on GitHub."""
    try:
        return repo_of(cfg, url)[0]
    except KeyError:
        return repo


def run_row(engine: Engine, run: Run, events: list[dict[str, Any]], runs: list[Run], snoozed: bool) -> Found:
    mine = [e for e in events if e["repo"] == run.repo and e["key"] == run.key]
    stopped = [e for e in mine if e.get("held_as") in ("stop", "wait")]
    step = run.current["id"] if run.current else ""
    waiting = behind(runs, run.repo, run.key)
    one = Found(stops.ident(run, mine), "", "", ref=name(run), holds_up=said_holding(waiting, "run"), order=(snoozed, rank(doing(run), run)), holds=[name(run)], repo=run.repo, key=run.key, run=run, since=moved_at(mine).get((run.repo, run.key), ""))
    if run.your_turn:
        one.kind, one.ask = "talk", f"{run.key} waits for you to talk at {step}."
        one.why_now = [engine.next_action(run)]
    elif run.stands not in ("stop", "wait"):
        one.kind = "draft"
        one.ask = f"A draft PR waits for your review: {run.pr}" if engine.reviewable(run) else f"{run.key} has a draft waiting for you to post: {run.pr}"
        one.why_now = [engine.next_action(run)]
    else:
        gate = run.stands == "wait" and bool(run.current) and run.current["kind"] == "gate"
        one.kind = "gate" if gate else "stop"
        one.since = stopped[-1]["at"] if stopped else one.since
        try:
            fill(one, cards(engine, run))
        except UNREADABLE as failed:  # the run is still stopped, so it stays on the list
            one.ask, one.why_now = (run.reason or f"{run.key} stopped at {step}.").splitlines()[0], [f"Its card can't be read: {failed}"]
    return one


def reasons(card: Ask) -> list[str]:
    return [line.removeprefix("Why now: ") for line in card.context if not line.startswith("Recommendation: ")]


def choices_of(card: Ask) -> list[tuple[int, str, str, str]]:
    """The rows a card has that one command sends, by the card's own numbers."""
    return [(n, unmarked(label, words), command, words) for n, (label, command, words) in zip(numbered(card), card.options) if command not in (TALK, SEND_BACK, DROP_IT, APPLY_EDIT)]


def unmarked(label: str, words: str) -> str:
    """An agent's option without the board's mark, as the list gives the pick on its own. What a pick at a gate does stays."""
    return label.removesuffix(RECOMMENDED) if label == words + RECOMMENDED or bare(label) == words else label


def why_of(card: Ask) -> str:
    return next((line.removeprefix("Recommendation: ") for line in card.context if line.startswith("Recommendation: ")), "")


def fill(one: Found, asked: list[Ask]) -> None:
    one.cards = asked
    if len(asked) == 1:
        card = asked[0]
        one.ask, one.why_now, one.options = card.question, reasons(card), choices_of(card)
        one.picked = numbered(card)[0] if card.recommended and one.options else None
        one.why = why_of(card)
        return
    one.ask = "; ".join(card.question for card in asked)
    one.why = " ".join(f"{card.question} {numbered(card)[0]}. {unmarked(card.options[0][0], card.options[0][2])} {why_of(card)}" for card in asked if card.recommended)
    for card in asked:
        one.why_now += [card.question, *reasons(card), *(f"{n}. {text}" for n, text, _, _ in choices_of(card))]


def text_of(one: Found) -> str:
    picked = next((text for n, text, _, _ in one.options if n == one.picked), "")
    advice = f"{one.picked}. {picked}. {one.why}" if one.picked else one.why or "none"
    facts = one.why_now if one.kind == "queue" else []
    lines = [f"  {one.number}. {one.ask}", *(f"     {fact}" for fact in facts), f"     Holds up: {one.holds_up}", f"     Recommendation: {advice}", f"     Age: {ago(time.time() - stamp(one.since))}"]
    return "\n".join(lines + ([f"     You chose {one.choice}. Press {one.your_key}."] if one.your_key else []))


def record(engine: Engine, one: Found, choice: str, via: str) -> None:
    channel = "card" if via == "board" else "chat" if "CLAUDECODE" in engine.environ else "terminal"
    engine.store.note(one.repo, one.key, "decided", decision=one.number, ask=one.ask, choice=choice, via=channel, place=one.place)


@contextmanager
def unlogged_on_failure() -> Iterator[None]:
    """The record never stops an answer, as `drop` is how you clear a run with a broken file."""
    try:
        yield
    except UNREADABLE as failed:
        print(f"workshop: this answer isn't logged: {failed}", file=sys.stderr)


def went_in(engine: Engine, urls: list[str]) -> None:
    """A merge command that passed takes its PR off the list at once, unless it waits for checks or its go was dropped."""
    waiting = read_state(engine.store, MERGING) | read_state(engine.store, DROPPED)
    with locked_state(engine) as state:
        state["merged"] = sorted({*state.get("merged", []), *(url for url in urls if url not in waiting)})


def watch(engine: Engine, cfg: dict[str, Any], store: Store, argv: list[str], via: str) -> Callable[[int], None] | None:
    """For a command that answers without `decide`: what to call with its exit code, which logs each decision it answered."""
    command, words = argv[0], argv[1:]
    runs = store.all()
    if command in RUN_ANSWERS:
        targets = {f"run|{name(run)}|" for run in runs if words[0] in (run.key, name(run))}
        choice = APPLY if command == APPLY_EDIT else " ".join(words[1:] if command == "answer" else [command, *words[1:]])
    elif command == "merge":
        known = {p["url"] for p in read_state(store, SNAPSHOT).get("prs", {}).get("items", [])} | set(read_state(store, DROPPED)) | {run.pr for run in runs}
        targets = {f"pr|{word.rstrip('/')}|" for word in words if word.rstrip("/") in known}
        choice = command
    elif command == "follow-ups":
        targets = {f"follow|{number}" for number in words[1:] if read_state(store, followups.STATE)}
        choice = words[0] if words else ""
    else:
        folder = here() if runs else ""
        targets = {f"run|{name(run)}|draft|" for run in runs if run.worktree == folder}
        choice = command
    if not targets:
        return None

    def open_now() -> dict[str, Found]:
        return {one.ident: one for one in listing(engine, cfg) if any(one.ident == t or t.endswith("|") and one.ident.startswith(t) for t in targets)}

    before: dict[str, Found] = {}
    with unlogged_on_failure():
        before = open_now()
    landed = read_state(store, LANDED)

    def after(code: int) -> None:
        with unlogged_on_failure():
            if command == "merge" and code == 0:
                went_in(engine, [one.url for one in before.values()])
            left = open_now() if before else {}
            for ident, one in before.items():
                # A merge that fails also forgets a dropped go, and a yes to a changed diff makes a new stop, so only a go that took counts.
                took = not one.url and command != APPLY_EDIT or code == 0 or one.url in read_state(store, MERGING) or read_state(store, LANDED).get(one.url) != landed.get(one.url)
                if ident not in left and took:
                    record(engine, one, choice, via)

    return after


def refuse(one: Found, why: str) -> ToolError:
    listed = "".join(f"\n  {n}. {text}" for n, text, _, _ in one.options)
    return ToolError(f"{why}{listed}")


def option(one: Found, choice: str) -> tuple[int, str, str, str] | None:
    """The option a choice names, or None for your own words."""
    if choice == "yes":
        if one.picked is None:
            raise refuse(one, f"Decision {one.number} has no recommendation, so name an option.")
        choice = str(one.picked)
    if not choice.isdecimal():
        return None
    if found := next((o for o in one.options if o[0] == int(choice)), None):
        return found
    raise refuse(one, f"Decision {one.number} has no option {choice}.")


def plain(words: str) -> str:
    """As a label is matched: any case and spacing, with no end mark and no `(recommended)`."""
    return " ".join(words.split()).replace("\u2019", "'").replace(" (recommended)", "").rstrip(".!? ").casefold()


def forms(label: str) -> set[str]:
    """The ways to type a card's label: with or without its gain and cost, and without the marks."""
    return {plain(part) for part in (label, bare(label), label.rsplit(": ", 1)[0])}


def matched(rows: Iterable[tuple[Any, ...]], said: str) -> tuple[Any, ...] | None:
    """The row of a label, a command and words that was typed, or None. Letter for letter comes first, then the closest way to read a label. Of two that fit as closely, a no wins: docs/reference/commands.md, Answering a stop."""
    typed, read, rows = said.strip(), plain(said), list(rows)
    ways = (
        lambda label, words: typed in (label, bare(label), words.strip()),
        lambda label, words: read in (plain(label), plain(bare(label))) or typed.casefold() == words.strip().casefold(),
        lambda label, words: read in forms(label),
    )
    hits = ([row for row in rows if way(row[0], row[2])] for way in ways) if read else ()
    return min(next(filter(None, hits), []), key=lambda row: row[1] == "approve", default=None)


def no_yes(one: Found) -> ToolError:
    return ToolError(f"`decide` can't apply a diff. Press {ANSWER_KEY} on {one.ref} on the board, or run `workshop {APPLY_EDIT} {one.ref}` in your own terminal.")


def spelled(one: Found, choice: str) -> str:
    """The choice, as a number where it spells out an option. Refuses what would send back a gate or retry a run by mistake."""
    if choice in ("yes", "talk") or choice.isdecimal():
        return choice
    rows = [(*row, n) for card in one.cards for n, row in zip(numbered(card), card.options)] or [(*row, n) for n, *row in one.options]
    hit = matched(rows, choice)
    if hit and len(one.cards) < 2:
        _, command, _, number = hit
        if command == TALK:
            return "talk"
        if command == APPLY_EDIT:
            raise no_yes(one)
        if command in (DROP_IT, SEND_BACK):
            run_it = f"workshop drop {one.ref}" if command == DROP_IT else f"workshop send-to {one.ref} <step>"
            raise ToolError(f"`decide` can't send that. Run `{run_it}`.")
        return str(number)
    typed = [word for word in re.findall(r"\w+", choice.casefold()) if not word.isdecimal()]
    first = next((word for word in typed if word != "i"), "")
    agrees = hit or plain(choice) in YES_PHRASES or first in CLEAR_YES or all(word in YES_WORDS for word in typed)
    if one.run and one.run.edit_digest and (agrees or first == APPLY):
        raise no_yes(one)
    if one.cards and one.run and at_gate(one.run) and agrees:
        how = f"Say `yes`, the number of an option or your change, the change first. To accept it as it is, run `workshop approve {one.ref}`."
        raise refuse(one, f"That would reject decision {one.number}. {how}")
    return choice


def hold(engine: Engine, one: Found, choice: str, key: str) -> None:
    """A choice that waits for your own key stays on the row."""
    with locked_state(engine) as state:
        if row := state["rows"].get(one.ident):
            row |= {"choice": choice, "your_key": key}


def gone(number: int | str) -> ToolError:
    return ToolError(f"Decision {number} is gone. `workshop needs-you` lists what waits now.")


def decide(engine: Engine, cfg: dict[str, Any], number: str, choice: str) -> int:
    one = next((found for found in listing(engine, cfg) if str(found.number) == number), None)
    if one is None or engine.expected not in (None, one.ident):  # its number can go to another question
        raise gone(number)
    engine.deciding = True  # what this sends is what the person said
    try:
        return decide_one(engine, cfg, number, one, choice.strip())
    except ToolError as failed:
        from . import question_guard  # here, as that file loads this one

        if one.run and question_guard.needs_click(engine, one.run):
            raise ToolError(f"{failed}\n{question_guard.to_the_box(one.ref)}") from failed
        raise


def decide_one(engine: Engine, cfg: dict[str, Any], number: str, one: Found, choice: str) -> int:
    choice = choice.lower() if choice.lower() in ("yes", "talk") else choice
    choice = "talk" if plain(choice) in forms(TALK_ROW) | {"talk it through"} else choice
    if not choice:
        raise ToolError("Say `yes`, the number of an option, `talk` or your own words.")
    if one.kind == "lead":
        return decide_lead(engine, one, choice)
    if one.kind == "queue":
        return decide_queue(engine, cfg, one, choice)
    if one.to_do:
        raise ToolError(f"No answer clears decision {number}, so nothing was sent. {one.to_do}")
    if one.run and (one.kind == "talk" or one.kind == "draft" and choice == "talk"):
        if choice not in ("talk", "yes"):
            raise ToolError(f"{one.run.key} waits for you to talk, so say `talk` and answer in its pane.")
        engine.tools.focus(one.run.pane)
        return 0
    if one.kind == "draft" and one.run:
        hold(engine, one, choice, YOUR_REVIEW_KEY)
        print(f"{one.ask}\nPress {YOUR_REVIEW_KEY} in its workspace to finish it.")
        return 0
    if choice == "talk":
        if not one.run or one.kind == "draft":
            raise ToolError(f"Decision {number} has no run to open a talk for.")
        return engine.dispatch("talk", one.ref)
    if one.kind == "merge" and not one.head:
        raise ToolError(f"The list has no commit to merge for {one.url}. Check the PR, then run `workshop merge {one.url} <commit>` with the commit you checked.")
    choice = spelled(one, choice)
    if choice == "talk":  # the card's own row, spelled out
        return engine.dispatch("talk", one.ref)
    if one.run and at_gate(one.run) and one.cards and one.cards[0].command.startswith("send-to") and choice != "yes" and not choice.isdecimal():
        command, words = stops.meant(engine, one.run, choice)
        if command == "approve":  # `Waiting on data` or `places:`, which are no option of the card
            return send(engine, cfg, one, command, words, choice)
    if len(one.cards) > 1:
        return send_series(engine, cfg, one, choice)
    found = option(one, choice)
    if found is None:
        if not one.cards or not one.cards[0].command:
            told, but = stops.lead(engine, one.run, "run") if one.run else ("Run", ())
            ways = " or ".join(dict.fromkeys([*([stops.ways(engine, one.run, but=but)] if one.run and one.kind != "gate" else []), f"`workshop drop {one.ref}`"]))  # a gate can't be settled unread
            unread = f"Decision {number} takes no answer. {told} {ways}." if one.cards else f"Decision {number}'s card can't be read. {told} {ways}."
            raise refuse(one, unread if one.run and not one.options else f"Decision {number} takes one of its options.")
        return send(engine, cfg, one, one.cards[0].command, choice, choice)
    _, text, command, words = found
    if one.kind == "merge":
        return send_merge(engine, cfg, one, text)
    if one.ident.startswith("follow|"):
        return send_and_record(engine, cfg, one, text, "follow-ups", command, words)
    return send(engine, cfg, one, command, words, words if bare(text) == words else text)


def send_series(engine: Engine, cfg: dict[str, Any], one: Found, choice: str) -> int:
    """Several questions take one answer, as the engine takes one for each stop."""
    asked = "".join(f"\n  {card.question}" for card in one.cards)
    if choice.isdecimal():
        raise ToolError(f"Decision {one.number} asks several questions, so answer them in words:{asked}")
    command = one.cards[0].command
    if choice != "yes":
        return send(engine, cfg, one, command, choice, choice)
    if not all(card.recommended for card in one.cards):
        raise ToolError(f"Not every question in decision {one.number} has a recommendation, so answer in words:{asked}")
    command = next((card.options[0][1] for card in one.cards if card.options[0][1].startswith("send-to ")), command)  # one fix takes them all to the build
    command, words = joined(command, [(card.asked, *card.options[0][1:]) for card in one.cards])
    return send(engine, cfg, one, command, words, words)


def send(engine: Engine, cfg: dict[str, Any], one: Found, command: str, words: str, choice: str) -> int:
    """As the board sends a row of the card."""
    if command == "merge-listed" and one.run and not engine.person:
        for url in listed_prs(engine.store.files(one.run)):
            if why := merge_refusal(engine, cfg, repo_of(cfg, url)[0], url):
                hold(engine, one, choice, ANSWER_KEY)
                print(f"Only you can merge these: {why}. Press {ANSWER_KEY} on {one.ref} on the board.")
                return 0
    return send_and_record(engine, cfg, one, choice, *spell(command, one.ref, words))


def send_merge(engine: Engine, cfg: dict[str, Any], one: Found, choice: str) -> int:
    if not engine.person and (why := merge_refusal(engine, cfg, repo_of(cfg, one.url)[0], one.url)):
        hold(engine, one, choice, MERGE_KEY)
        print(f"Only you can merge this: {why}. Press {MERGE_KEY} on it on the board.")
        return 0
    notice = read_state(engine.store, DROPPED).get(one.url)
    code = send_and_record(engine, cfg, one, choice, "merge", one.url, one.head)
    if code and notice:  # a merge forgets the notice before it can fail
        engine.store.write(DROPPED, read_state(engine.store, DROPPED) | {one.url: notice})
    return code


def send_and_record(engine: Engine, cfg: dict[str, Any], one: Found, choice: str, *args: str) -> int:
    def still_asked() -> None:
        if all(left.ident != one.ident for left in listing(engine, cfg)):
            raise gone(one.number)

    if code := engine.dispatch(*filter(None, args), still=still_asked):
        return code
    if one.url:
        went_in(engine, [one.url])
    if all(left.ident != one.ident for left in listing(engine, cfg)):
        record(engine, one, choice, engine.via)
    return 0


def decide_lead(engine: Engine, one: Found, choice: str) -> int:
    if choice == "talk":
        print(f"Decision {one.number} stays open while you talk it through.")
        return 0
    found = option(one, spelled(one, choice))
    said = found[1] if found else choice
    with locked_state(engine) as state:
        if not state["rows"].pop(one.ident, None):
            raise gone(one.number)
        record(engine, one, said, engine.via)
    print(f"{one.ask}\n{said}")
    return 0


def decide_queue(engine: Engine, cfg: dict[str, Any], one: Found, choice: str) -> int:
    """A yes is `workshop queue`, under its rules. A no leaves the work item where it is."""
    from . import gate_pick  # here, as that file loads this one

    found = option(one, {"yes": "1", "no": "2"}.get(plain(choice)) or spelled(one, choice))
    if found is None:
        raise refuse(one, f"Decision {one.number} takes `yes`, `no` or one of its options.")
    if found[2]:
        return send_and_record(engine, cfg, one, found[1], found[2], one.ref)
    if not gate_pick.close_queue(engine, one.ref):
        raise gone(one.number)
    record(engine, one, found[1], engine.via)
    print(f"{one.ask}\n{found[1]}")
    return 0


def add(engine: Engine, file: str) -> str:
    try:
        text = Path(file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as failed:
        raise ToolError(f"Can't read {file}: {failed}") from failed
    _, found, problems = parse(text)
    holds = HOLDS.search(text)
    problems += [] if holds else ["`Holds up:` is missing. Say what waits on this."]
    problems += ["Write one card to a file."] if len(found) > 1 else []
    if problems:
        raise ToolError("\n".join(["Nothing added.", *problems]))
    card = found[0]
    held = {"ask": card.ask, "why_now": list(card.why_now), "options": [list(o) for o in card.options], "picked": card.picked(), "why": card.reason(), "holds_up": holds[1].strip()}
    with locked_state(engine) as state:
        number = give_number(state)
        state["rows"][f"lead|{number}|{now()}"] = {"number": number, "since": now(), "card": held}
    return f"Added decision {number}."


def drop(engine: Engine, number: str) -> str:
    with locked_state(engine) as state:
        ident = next((ident for ident, row in state["rows"].items() if "card" in row and str(row["number"]) == number), None)
        if ident is None:
            raise ToolError(f"Decision {number} isn't a question from the Principal.")
        del state["rows"][ident]
    return f"Dropped decision {number}."


def decide_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> int:
    return decide(engine, cfg, argv[1], " ".join(argv[2:]))


def ask_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    if argv[1] == "drop" and len(argv) < 3:
        raise ToolError("Say `workshop ask drop <number>`.")
    print(drop(engine, argv[2]) if argv[1] == "drop" else add(engine, argv[1]))


COMMANDS = {"decide": Command("decide <number> <choice>", 2, decide_command), "ask": Command("ask <file> | ask drop <number>", 1, ask_command)}
EVENTS = {
    "decided": Event(
        "2026-12-22",
        "A decision on the list of `workshop needs-you` was answered.",
        {"decision": Field("its number on the list", mark=NUMBER), "ask": Field("what was asked"), "choice": Field("the option's words, your own words, or the command you ran"), "via": Field("`card` from the board, `chat` from a Claude session, else `terminal`", mark=NAME)},
        {"place": Field("where it stood on the list as it was answered, from 1", "2026-12-24", mark=NUMBER)},
    )
}
