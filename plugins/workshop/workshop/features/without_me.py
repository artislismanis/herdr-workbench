"""What each repo lets happen without a person, from `[repos.<name>.without_me]`. With no table, nothing does."""

from collections.abc import Callable, Mapping
from typing import Any

from .. import acting
from ..doctor import Result
from ..engine import Engine
from ..events import Event, Field
from ..launch import acts_of, prepare_source
from ..pipeline import RISKS, SIZES
from ..profiles import CELLS
from ..shell import ToolError
from ..without_me import allowed, queue_refusal
from . import Command, gate_pick, question_guard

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
        queues = f"talks and the Principal queue {in_words(allowed(cfg, name, 'queue'))}" if allowed(cfg, name, "queue") else "only you queue"
        yours = "skips" if repo.get("merge") == "admin" else "needs"
        found.append(Result(f"{name}: without you", True, note=f"{queues}. {alone_too[0].upper()}{alone_too[1:]}. Your own merge {yours} a review by others"))
    return found


def queue(engine: Engine, cfg: dict[str, Any], work_item: str) -> str:
    name, _, key = work_item.partition("/")
    if name not in cfg["repos"] or not key:
        raise ToolError(f"Name the work item as <repo>/<key>, with a repo from {', '.join(cfg['repos'])}.")
    source, prep = prepare_source(cfg, name), f"prep-{key}"
    if engine.store.exists(name, key):
        gate_pick.close_queue(engine, work_item)
        raise ToolError(f"{key} is already in delivery.")
    queued = source.queued()
    taken, new = engine.takes(source, name, key)
    if key in queued:
        gate_pick.close_queue(engine, work_item)
        if not (taken := [one for one in taken if one not in queued]):
            return f"{key} is already queued."
        key = taken[0]  # a refusal names a work item that can still be queued
    elif key not in taken:
        gate_pick.close_queue(engine, work_item)
        raise ToolError(f"{key} is closed, so nothing was queued.")
    unqueued = tuple(one for one in taken if one not in queued)  # a label alone is no go for the Principal
    clicks = {}
    if not engine.person and acting.in_lead_tab(engine.store.root):
        clicks = {one: click for one in unqueued if (click := question_guard.work_item_click(engine, cfg, name, one))}
    left = tuple(one for one in unqueued if one not in clicks)
    if left and (why := queue_refusal(engine, cfg, name, key, keys=left)):
        raise ToolError(why)
    with question_guard.using(engine, list(clicks.values())):
        engine.put_in_queue(source, taken, new)
    gate_pick.close_queue(engine, *(f"{name}/{one}" for one in taken))
    for one, click in clicks.items():
        engine.store.note(name, one, "queued_by_go", words=f"{click['question']}\n{click['said']}")
    return f"Queued {', '.join(f'{name}/{one}' for one in taken)}."


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    locked(lambda: print(queue(engine, cfg, argv[1])))


COMMANDS = {"queue": Command("queue <repo>/<key>", 1, command)}
EVENTS = {"queued_by_go": Event("2026-12-24", "The Principal queued a work item on a click of yours in a question box. It is logged under the work item.", {"words": Field("the question in the box, then the option you picked")})}
