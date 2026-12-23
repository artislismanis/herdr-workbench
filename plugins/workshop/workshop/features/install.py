"""The tick installs a new `main` of workshop, where `[lead] act` has `install`: install.md."""

from functools import partial
from pathlib import Path
from typing import Any

from .. import updates
from ..engine import Engine
from ..launch import TICK_WAIT, acts_of, locked
from ..shell import ToolError

STATE = "workshop-install-failed.json"  # the commit the tick leaves alone


def tick_last(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    if "install" not in acts_of(cfg) or not updates.installed_copy(updates.CHECKOUT, updates.LINK):
        return
    try:
        updates.fetch(updates.CHECKOUT)  # before the lock, as a slow remote holds nothing else up
    except ToolError as unread:
        print(f"install: {unread}")
        return
    if not locked(root, partial(install, engine), TICK_WAIT, "install"):
        print("install: didn't get a turn, so the next tick installs")


def install(engine: Engine) -> None:
    new = updates.behind(updates.CHECKOUT)
    before = engine.store.read(STATE)
    if not new or new == before.get("failed"):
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
        mark()
        engine.store.note("workshop", "install", "check_failed", reason=f"installing {new[:7]}: {failed}")
        engine.tools.notify(f"Workshop: {new[:7]} wasn't installed", str(failed))
    else:
        engine.store.write(STATE, {})
        print(said)
