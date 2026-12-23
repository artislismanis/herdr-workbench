"""Once an hour, ends each stopped run whose ticket is closed and clears its worktree. leftovers.md has the rules."""

from pathlib import Path
from typing import Any

from ..engine import STOPS, Engine

STATE = "leftovers.json"  # when the last look was
EVERY = 3600


def consult(engine: Engine, cfg: dict[str, Any]) -> dict[str, Any]:
    """The runs whose ticket is closed, read outside the lock. Only runs that still have a worktree cost a read."""
    if not cfg.get("repos") or engine.clock() - engine.store.read(STATE).get("looked", 0) < EVERY:
        return {}
    engine.store.write(STATE, {"looked": engine.clock()})  # first, so a failure isn't tried again every tick
    closed = []
    for run in engine.store.all():
        if run.repo not in cfg["repos"] or run.status == "running" or not run.worktree or not Path(run.worktree).is_dir():
            continue
        try:
            if engine.source_for(run).closed(run.key):
                closed.append([run.repo, run.key])
        except STOPS as failed:
            engine.store.note(run.repo, run.key, "check_failed", reason=f"leftovers: {failed}")
    return {"closed": closed} if closed else {}


def settle(engine: Engine, found: dict[str, Any]) -> None:
    for repo, key in found["closed"]:
        if engine.store.exists(repo, key):
            run = engine.store.load(repo, key)
            try:
                engine.tidy_closed(run)
            except STOPS as failed:  # its worktree has gone, so `workshop drop` or a retry takes it from there
                engine.store.event(run, "check_failed", reason=f"leftovers: {failed}")
