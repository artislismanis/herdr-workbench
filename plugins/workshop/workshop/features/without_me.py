"""What each repo lets happen without a person, from `[repos.<name>.without_me]`. With no table, nothing does."""

from collections.abc import Callable, Mapping
from typing import Any

from ..doctor import Result
from ..engine import Engine
from ..launch import acts_of, prepare_source
from ..pipeline import RISKS, SIZES
from ..profiles import CELLS
from ..shell import ToolError
from ..without_me import allowed, queue_refusal
from . import Command

LISTS = ("queue", "merge", "admin")


def check_config(cfg: Mapping[str, Any]) -> str:
    for name, repo in cfg.get("repos", {}).items():
        where, table = f"repos.{name}.without_me", repo.get("without_me", {})
        if not isinstance(table, dict) or set(table) - set(LISTS):
            return f"{where} must be a table that holds only {', '.join(LISTS)}"
        for act, cells in table.items():
            if not isinstance(cells, list) or not all(cell in CELLS for cell in cells):
                return f"{where}.{act} must be a list of cells from {', '.join(CELLS)}"
        if extra := [cell for cell in table.get("admin", []) if cell not in table.get("merge", [])]:
            return f"{where}.admin has {', '.join(extra)}, which {where}.merge leaves out"
    return ""


def in_words(cells: list[str]) -> str:
    """High risk first, then the biggest."""
    ranked = sorted(set(cells), key=lambda cell: [-order.index(part) for part, order in zip(cell.split("-")[::-1], (RISKS, SIZES))])
    return ", ".join("{} at {} risk".format(*cell.split("-")) for cell in ranked) or "nothing"


def doctor(cfg: dict[str, Any]) -> list[Result]:
    off = "" if "merge" in acts_of(cfg) else " once `[lead] act` has merge"
    found = []
    for name, repo in cfg.get("repos", {}).items():
        cells, admin = allowed(cfg, name, "merge"), allowed(cfg, name, "admin")
        alone_too = f"workshop merges {in_words(cells)}{off}. Of those, {in_words(admin)} without a review by others" if cells else "only you merge"
        queues = f"the lead queues {in_words(allowed(cfg, name, 'queue'))}" if allowed(cfg, name, "queue") else "only you queue"
        yours = "skips" if repo.get("merge") == "admin" else "needs"
        found.append(Result(f"{name}: without you", True, note=f"{queues}. {alone_too[0].upper()}{alone_too[1:]}. Your own merge {yours} a review by others"))
    return found


def queue(engine: Engine, cfg: dict[str, Any], ticket: str) -> str:
    name, _, key = ticket.partition("/")
    if name not in cfg["repos"] or not key:
        raise ToolError(f"Name the ticket as <repo>/<key>, with a repo from {', '.join(cfg['repos'])}.")
    source, prep = prepare_source(cfg, name), f"prep-{key}"
    if engine.store.exists(name, key):
        raise ToolError(f"{key} is already in delivery.")
    if key in (queued := source.queued()):
        return f"{key} is already queued."
    parts = tuple(part for part in engine.store.parts(name, key) if part not in queued and not engine.store.exists(name, part))  # they wait on this one, so they go with it
    if why := queue_refusal(engine, cfg, name, key, parts=parts):
        raise ToolError(why)
    tried = []
    try:
        for one in (key, *parts):
            tried.append(one)
            source.enqueue(f"prep-{one}")
    except Exception:
        for one in tried:
            source.dequeue(f"prep-{one}")  # it labels before it moves
        raise
    return f"Queued {', '.join(f'{name}/{one}' for one in (key, *parts))}."


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    locked(lambda: print(queue(engine, cfg, argv[1])))


COMMANDS = {"queue": Command("queue <repo>/<key>", 1, command)}
