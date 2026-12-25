"""A cheap AI read gives a work item the size or risk label it lacks, as a job of its own: rate.md."""

import fcntl
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import risk, sizing
from ..engine import Engine
from ..engine_base import STOPS
from ..finishing import on_its_own
from ..launch import being_prepared, prepare_source, running
from ..shell import ToolError
from ..sources import PrepareSource, left_queue, make_source, needs_labels, takes_labels
from ..store import SNAPSHOT, read_state
from ..throttle import until
from ..tick import in_turn
from . import Command
from .hide_tokens import hide

USAGE = "rate [<repo> [<key>]]"
STATE = "rate.json"  # `until` ends the wait, `failed` has each reason with the oldest first, `tries`, `reads` and `idle` cap the timer
LOCK = "rate.lock"  # its own, as a read can outlast many ticks
WAIT = 60 * 60
TRIES = 3  # failures before the timer leaves a work item alone
HOURLY = 10  # ratings the timer starts in an hour, at most
READERS = {"size": sizing, "risk": risk}
SETTLED = {"size": "sized", "risk": "rated"}


def failures(store: Any) -> dict[str, str]:
    """Why the last rating of each work item failed, for the hold to say."""
    return read_state(store, STATE).get("failed", {})


def _record(engine: Engine, work_item: str, why: str = "", began: bool = False) -> int:
    """A reason starts the wait, and none ends it. Gives the number of failures, counting a read that has only begun."""
    state, now = read_state(engine.store, STATE), engine.clock()
    failed, tries = state.get("failed", {}), state.get("tries", {})
    reads = [at for at in state.get("reads", []) if at > now - WAIT]
    failed.pop(work_item, None)  # to the back, so it is tried after the rest
    if began:
        tries[work_item] = tries.get(work_item, 0) + 1
        reads.append(now)
    if why:
        failed[work_item] = why
    count = tries.get(work_item, 0) if why else tries.pop(work_item, 0)
    engine.store.write(STATE, state | {"until": now + WAIT if why else 0, "failed": failed, "tries": tries, "reads": reads})
    return count


def _waiting(engine: Engine) -> float:
    """Seconds until the timer may rate again, after a failure or a full hour of reads."""
    state, now = read_state(engine.store, STATE), engine.clock()
    reads = [at for at in state.get("reads", []) if at > now - WAIT]
    full = reads[-HOURLY] + WAIT if len(reads) >= HOURLY else 0
    return max(0.0, state.get("until", 0) - now, full - now)


def _settled(history: list[dict[str, Any]], name: str, key: str) -> set[str]:
    """The kinds the log has had a size or a risk for. The timer goes by this where a source keeps no history of labels."""
    found = set()
    for e in history:
        if e["repo"] == name and e["key"].removeprefix("prep-") == key:
            found |= {kind for kind, event in SETTLED.items() if e["type"] == event or e["type"] == "profiled" and e.get(f"{event}_by") in ("prepare", "label")}
    return found


def _flagged(engine: Engine, cfg: dict[str, Any]) -> list[str]:
    """Queued work items the last poll saw with a label to add, and no run."""
    return [
        f"{name}/{item['key']}"
        for name, found in read_state(engine.store, SNAPSHOT).get("repos", {}).items()
        for item in found.get("items", [])
        if item.get("unrated") and name in cfg["repos"] and not engine.store.exists(name, item["key"]) and not being_prepared(engine, name, item["key"])
    ]


def _unread(engine: Engine, name: str, key: str, why: object) -> None:
    """Logged too, as nobody sees what the timer's job prints."""
    said = hide(" ".join(str(why).split()))
    print(f"{name}/{key}: {said}")
    engine.store.note(name, key, "check_failed", reason=f"The AI rating couldn't read it: {said}")


def _rate(engine: Engine, name: str, key: str, source: PrepareSource, missing: list[str]) -> str:
    """Adds each label in `missing`, and never removes one."""
    work_item, added = f"{name}/{key}", []

    def held() -> dict[str, list[str]]:
        return source.held(source.work_item.labels(key))

    def settled(kind: str, value: str, by: str) -> None:
        if kind == "size":  # logged under the bare key, so `Store.sized` never reads it: rate.md
            engine.store.note(name, key, "sized", size=value, by=by, suggested="")
        else:
            engine.store.note(name, key, "rated", risk=value, by=by, suggested="")

    _record(engine, work_item, "The AI rating started and hasn't finished.", began=True)  # first, so a job that's killed waits too
    try:
        logged = _settled(engine.store.history(), name, key)
        for kind, found in held().items():
            if len(found) == 1 and kind not in logged:
                settled(kind, found[0], "label")
        read = source.vetted(key)
        for kind in missing:
            answer = engine.tools.claude(READERS[kind].prompt(read), sizing.MODEL, [], tags={"repo": name, "ticket": key, "step": kind})
            engine.store.note(name, key, "spent", step=kind, check=True, **{k: v for k, v in answer.items() if k != "result"})
            value = READERS[kind].parse(answer["result"])[0]
            if not value:
                raise ToolError(f"the {kind} answer was in the wrong shape")
            if by_hand := held()[kind]:  # added during the read
                if len(by_hand) == 1:
                    settled(kind, by_hand[0], "you")
                continue
            [label] = source.rating(value, value)  # a size is no risk, so only one of the two counts
            source.work_item.tag(key, label)
            there = True  # the write went through, so the log credits the AI unless the label is seen to be missing
            try:
                there = value in held()[kind]
            finally:
                if there:
                    settled(kind, value, "ai")
            if not there:
                raise ToolError(f"the label {label} isn't on the work item after adding it")
            added.append(label)
    except STOPS as failed:
        why = f"The AI rating failed: {hide(' '.join(str(failed).split()))}"
        count = read_state(engine.store, STATE)["tries"][work_item]
        if count >= TRIES:
            why += f" It has failed {count} times, so the timer leaves it alone."
        _record(engine, work_item, why)
        engine.store.note(name, key, "check_failed", reason=why)
        if count == TRIES:
            engine.tools.notify(f"Workshop: {work_item} isn't rated", why)
        raise ToolError(f"{work_item}: {why}") from failed
    _record(engine, work_item)
    return f"{work_item}: added {' and '.join(added)}." if added else f"{work_item}: added no label, as it got one during the read."


def _next(engine: Engine, cfg: dict[str, Any], repo: str) -> tuple[str, str, set[str]] | None:
    """The first work item in the order of the queue to rate, and the kinds to leave alone on it. One that failed goes behind the rest. With no repo, it's the timer's: only work items that need labels."""
    unread: dict[str, str] = {}
    turns, _ = in_turn(engine, cfg | {"repos": {repo: cfg["repos"][repo]}} if repo else cfg, unread)
    for where, why in unread.items():
        _unread(engine, *where.split("/", 1), why)
    tries, history = read_state(engine.store, STATE).get("tries", {}), engine.store.history()
    failed = list(failures(engine.store))
    work_items = [(f"{name}/{key}", name, source, key) for name, source, keys in turns for key in keys]
    for work_item, name, source, key in sorted(work_items, key=lambda found: failed.index(found[0]) if found[0] in failed else -1):
        if not (repo or needs_labels(cfg["repos"][name], key)) or engine.store.exists(name, key) or being_prepared(engine, name, key) or tries.get(work_item, 0) >= TRIES:
            continue
        try:
            prepared = prepare_source(cfg, name)
            if not takes_labels(source, key) or not (missing := prepared.missing(source.labels(key))) or source.guard(key) or left_queue(source, key):
                continue
            once = prepared.once_labelled(key)
            settled = _settled(history, name, key) if once is None else once
            if "risk" in set(missing) - settled and prepared.from_outside(key):
                settled = settled | {"risk"}  # an outsider's words never rate risk on the timer: rate.md
        except STOPS as bad:
            _unread(engine, name, key, bad)
            continue
        if set(missing) - settled:
            return name, key, settled
    return None


def rate(engine: Engine, cfg: dict[str, Any], argv: list[str]) -> str:
    repo, key = [*argv[1:], "", ""][:2]
    if len(argv) > 3:
        raise ToolError(f"Say `workshop {USAGE}`.")
    if repo and repo not in cfg["repos"]:
        raise ToolError(f"The config has no repo named {repo}.")
    if repo:
        table = cfg["repos"][repo]
        takes = takes_labels(make_source(repo, table, cfg.get("jira", {})), key) if key else any(one.get("provider", one.get("source")) not in ("markdown", "command") for one in table.get("sources", [table]))
        if not takes:
            return "Workshop can't label work items in a Markdown folder or from a `command` source, so nothing was read."
    with (engine.store.root / LOCK).open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ToolError("A rating is already going, so nothing was read.") from None
        named, settled = bool(key), set()
        if not named:
            if left := _waiting(engine):
                return f"No rating starts for {until(left)}. `workshop rate <repo> <key>` rates one now."
            if not (found := _next(engine, cfg, repo)):
                if not repo:  # so a work item it passed over starts no job for an hour
                    engine.store.write(STATE, read_state(engine.store, STATE) | {"idle": {"until": engine.clock() + WAIT, "tickets": _flagged(engine, cfg)}})
                return "Nothing to rate."
            repo, key, settled = found
        source = prepare_source(cfg, repo)
        if named and source.closed(key):
            return f"{repo}/{key} is closed, so nothing was read."
        labels = source.work_item.labels(key)
        missing = [kind for kind in source.missing(labels) if kind not in settled]
        if not missing:
            return f"{repo}/{key} {source.unrated(labels)} Adding a label can't fix that." if source.unrated(labels) else f"{repo}/{key} has both labels."
        return _rate(engine, repo, key, source, missing)


def rate_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    print(rate(engine, cfg, argv))  # never `locked`: the tick must run while this reads


def tick_last(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    """Starts the job where the last poll saw a queued work item that lacks a label. It makes no call of its own."""
    idle = read_state(engine.store, STATE).get("idle", {})
    passed = set(idle.get("tickets", [])) if idle.get("until", 0) > engine.clock() else set()
    if set(_flagged(engine, cfg)) - passed and not _waiting(engine) and not engine.throttle.hold_new(len(running(engine))):
        on_its_own("rate")


COMMANDS = {"rate": Command(USAGE, 0, rate_command)}
