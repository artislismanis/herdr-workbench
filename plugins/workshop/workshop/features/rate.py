"""A cheap AI read gives a ticket the size or risk label it lacks, as a job of its own: rate.md."""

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
from ..sources import MarkdownSource, PrepareSource, make_source, needs_labels, owner
from ..store import SNAPSHOT, read_state
from ..throttle import until
from ..tick import in_turn
from . import Command
from .hide_tokens import hide

USAGE = "rate [<repo> [<key>]]"
STATE = "rate.json"  # {"until": when the wait ends, "failed": {"repo/key": why}}, the oldest failure first
LOCK = "rate.lock"  # its own, as a read can outlast many ticks
WAIT = 60 * 60
READERS = {"size": sizing, "risk": risk}
SETTLED = {"size": "sized", "risk": "rated"}


def failures(store: Any) -> dict[str, str]:
    """Why the last rating of each ticket failed, for the hold to say."""
    return read_state(store, STATE).get("failed", {})


def _record(engine: Engine, ticket: str, why: str = "") -> None:
    """A reason starts the wait, and none ends it."""
    failed = failures(engine.store)
    failed.pop(ticket, None)  # to the back, so it is tried after the rest
    if why:
        failed[ticket] = why
    engine.store.write(STATE, {"until": engine.clock() + WAIT if why else 0, "failed": failed})


def _waiting(engine: Engine) -> float:
    return max(0.0, read_state(engine.store, STATE).get("until", 0) - engine.clock())


def _rate(engine: Engine, name: str, key: str, source: PrepareSource, missing: list[str]) -> str:
    """Adds each label in `missing`, and never removes one."""
    ticket, added = f"{name}/{key}", []

    def held() -> dict[str, list[str]]:
        return source.held(source.ticket.labels(key))

    def settled(kind: str, value: str, by: str) -> None:
        if kind == "size":  # logged under the bare key, so `Store.sized` never reads it: rate.md
            engine.store.note(name, key, "sized", size=value, by=by, suggested="")
        else:
            engine.store.note(name, key, "rated", risk=value, by=by, suggested="")

    _record(engine, ticket, "The AI rating started and hasn't finished.")  # first, so a job that's killed waits too
    try:
        logged = {e["type"] for e in engine.store.history() if (e["repo"], e["key"]) == (name, key)}
        for kind, found in held().items():
            if len(found) == 1 and SETTLED[kind] not in logged:
                settled(kind, found[0], "label")
        read = source.ticket.get(key)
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
            source.ticket.tag(key, label)
            if value not in held()[kind]:
                raise ToolError(f"the label {label} isn't on the ticket after adding it")
            settled(kind, value, "ai")
            added.append(label)
    except STOPS as failed:
        why = f"The AI rating failed: {hide(' '.join(str(failed).split()))}"
        _record(engine, ticket, why)
        engine.store.note(name, key, "check_failed", reason=why)
        raise ToolError(f"{ticket}: {why}") from failed
    _record(engine, ticket)
    return f"{ticket}: added {' and '.join(added)}." if added else f"{ticket}: added no label, as it got one during the read."


def _next(engine: Engine, cfg: dict[str, Any], repo: str) -> tuple[str, str] | None:
    """The first ticket in the order of the queue to rate, with one that failed behind the rest. With no repo, it's the timer's: only tickets that need labels."""
    unread: dict[str, str] = {}
    turns, _ = in_turn(engine, cfg | {"repos": {repo: cfg["repos"][repo]}} if repo else cfg, unread)
    for where, why in unread.items():
        print(f"{where}: {why}")
    failed = list(failures(engine.store))
    tickets = [(f"{name}/{key}", name, source, key) for name, source, keys in turns for key in keys]
    for ticket, name, source, key in sorted(tickets, key=lambda found: failed.index(found[0]) if found[0] in failed else -1):
        if not (repo or needs_labels(cfg["repos"][name], key)) or engine.store.exists(name, key) or being_prepared(engine, name, key):
            continue
        try:
            if isinstance(owner(source, key)[0], MarkdownSource) or not prepare_source(cfg, name).missing(source.labels(key)) or source.guard(key):
                continue
        except STOPS as bad:
            print(f"{ticket}: {bad}")
            continue
        return name, key
    return None


def rate(engine: Engine, cfg: dict[str, Any], argv: list[str]) -> str:
    repo, key = [*argv[1:], "", ""][:2]
    if len(argv) > 3:
        raise ToolError(f"Say `workshop {USAGE}`.")
    if repo and repo not in cfg["repos"]:
        raise ToolError(f"The config has no repo named {repo}.")
    if repo:
        table = cfg["repos"][repo]
        folder = isinstance(owner(make_source(repo, table, cfg.get("jira", {})), key)[0], MarkdownSource) if key else all(one.get("provider", one.get("source")) == "markdown" for one in table.get("sources", [table]))
        if folder:
            return "A folder of Markdown tickets has no labels, so nothing was read."
    with (engine.store.root / LOCK).open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ToolError("A rating is already going, so nothing was read.") from None
        if not key:
            if left := _waiting(engine):
                return f"A rating failed, so none starts for {until(left)}. `workshop rate <repo> <key>` rates one now."
            if not (found := _next(engine, cfg, repo)):
                return "Nothing to rate."
            repo, key = found
        source = prepare_source(cfg, repo)
        labels = source.ticket.labels(key)
        if not (missing := source.missing(labels)):
            return f"{repo}/{key} {source.unrated(labels)} Adding a label can't fix that." if source.unrated(labels) else f"{repo}/{key} has both labels."
        return _rate(engine, repo, key, source, missing)


def rate_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    print(rate(engine, cfg, argv))  # never `locked`: the tick must run while this reads


def tick_last(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    """Starts the job where the last poll saw a queued ticket that lacks a label. It makes no call of its own."""
    wanted = any(
        item.get("unrated") and name in cfg["repos"] and not engine.store.exists(name, item["key"]) and not being_prepared(engine, name, item["key"])
        for name, found in read_state(engine.store, SNAPSHOT).get("repos", {}).items()
        for item in found.get("items", [])
    )
    if wanted and not _waiting(engine) and not engine.throttle.hold_new(len(running(engine))):
        on_its_own("rate")


COMMANDS = {"rate": Command(USAGE, 0, rate_command)}
