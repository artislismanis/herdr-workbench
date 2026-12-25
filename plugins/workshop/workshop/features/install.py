"""The tick installs a new `main` of workshop, where `[lead] act` has `install`: install.md."""

import textwrap
from collections import Counter
from functools import partial
from pathlib import Path
from typing import Any

from .. import updates
from ..engine import Engine
from ..launch import TICK_WAIT, acts_of, locked
from ..shell import ToolError
from ..store import Store
from .hide_tokens import hide

STATE = "workshop-install-failed.json"  # the commit the tick leaves alone, or the one that waits
REASON_ROOM = 500  # characters of the reason on the line of `workshop focus`


def saved(store: Store) -> dict[str, Any]:
    """The saved state, or nothing where its commit is installed by now."""
    state = store.read(STATE)
    commit = state.get("waits") or state.get("failed")
    if commit and updates.ancestor(updates.CHECKOUT, commit, updates.since(store, updates.CHECKOUT)):
        return {}
    return state


def reason(store: Store) -> str:
    """Why the tick hasn't installed, on one line, or nothing."""
    state = saved(store)
    said = f"The machine is at fault, and the tick will try again: {'; '.join(state['faults'])}" if "waits" in state else state.get("reason", "")
    return textwrap.shorten(hide(said), REASON_ROOM)


def likeness(lines: list[str]) -> Counter[str]:
    """The lines as they compare: in any order, and with no word that holds a digit told from another."""
    from .lead_wait import NUMBERED  # here, as lead_wait imports focus, which imports this file

    return Counter(NUMBERED.sub("N", line) for line in lines)


def standing(store: Store) -> tuple[Any, ...]:
    """What another command can move while a doctor runs outside the lock."""
    return updates.git(updates.CHECKOUT, "rev-parse", "HEAD"), store.read(updates.INSTALLED_STATE), store.read(STATE)


def tick_last(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    if "install" not in acts_of(cfg) or not updates.installed_copy(updates.CHECKOUT, updates.LINK):
        return
    try:
        updates.fetch(updates.CHECKOUT)  # before the lock, as a slow remote holds nothing else up
    except ToolError as unread:
        print(f"install: {unread}")
        return
    seen, faults = None, []
    if "waits" in saved(engine.store) and updates.behind(updates.CHECKOUT):
        seen = standing(engine.store)
        faults = updates.doctor_faults(updates.CHECKOUT)  # before the lock too, as it takes long
    if not locked(root, partial(install, engine, seen, faults), TICK_WAIT, "install"):
        print("install: didn't get a turn, so the next tick installs")


def install(engine: Engine, seen: tuple[Any, ...] | None = None, faults: list[str] | None = None) -> None:
    """`seen` and `faults` are what stood, and what failed, when the doctor of a waiting commit ran."""
    before = saved(engine.store)
    if (seen or "waits" in before) and seen != standing(engine.store):
        return
    new = updates.behind(updates.CHECKOUT)
    if not new or new == before.get("failed"):
        return
    if faults:
        if likeness(faults) != likeness(before["faults"]):
            engine.store.write(STATE, before | {"faults": faults})
        print(f"install: {new[:7]} waits, as the installed version fails the doctor")
        return

    def mark() -> None:
        engine.store.write(STATE, {"failed": new})

    try:
        # Never call `mark` sooner, or a commit that only had to wait gets skipped: install.md
        said = updates.update(engine.store, engine.tools, updates.CHECKOUT, updates.LINK, by_tick=mark, tip=new)
    except updates.Waiting as waiting:
        engine.store.write(STATE, before)  # a git lock is met after `mark`
        print(f"install: {waiting}")
    except ToolError as failed:
        # No write until both doctors are compared, so a tick killed here leaves the commit marked: install.md
        there = updates.doctor_faults(updates.CHECKOUT) if isinstance(failed, updates.DoctorFailed) else []
        if there and likeness(failed.lines) <= likeness(there):
            engine.store.write(STATE, {"waits": new, "faults": there})
            if "waits" in before:
                return
            why = f"The machine is at fault, as the installed version fails the doctor too: {'; '.join(there)}. The tick will try again once that version passes it."
        else:
            why = str(failed)
            engine.store.write(STATE, {"failed": new, "reason": why})
        engine.store.note("workshop", "install", "check_failed", reason=f"installing {new[:7]}: {why}")
        engine.tools.notify(f"Workshop: {new[:7]} wasn't installed", why)
    else:
        engine.store.write(STATE, {})
        print(said)
