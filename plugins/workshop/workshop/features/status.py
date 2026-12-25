"""`workshop status`: status.md."""

import json
import time
from collections.abc import Callable
from typing import Any

from .. import followups, lead, reconcile, suite, where
from ..boardview import ago
from ..engine import Engine
from ..engine_base import LANDING_HELD
from ..launch import load_held, running, state_root, your_pile
from ..merging import landing_on
from ..store import run_fields
from . import Command, leftovers


def show_status(engine: Engine, cfg: dict[str, Any], as_json: bool = False) -> None:
    runs = [run for run in engine.store.all() if not run.cleared]
    held = engine.throttle.hold_new(len(running(engine))) or your_pile(engine, cfg) or load_held(cfg)
    file = state_root() / "skipped.json"
    found = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    skipped = {work_item: reason for work_item, reason in found.items() if not engine.store.exists(*work_item.split("/", 1))}
    copies = leftovers.kept(engine.store)
    kept = {f"{run.repo}/{run.key}": f"{run.worktree or run.branch}: {why}" for run in runs if (why := engine.kept_why(run))}
    unpushed = {f"{run.repo}/{run.key}": left for run in runs if run.stands == "finished" and (left := engine.unpushed_left(run))}
    holds = engine.store.read(LANDING_HELD) if landing_on(cfg) else {}
    if line := suite.holding():
        owner = suite.run_in(runs, line["folder"])
        line["run"] = f"{owner.repo}/{owner.key}" if owner else ""
    waits = [{"run": f"{run.repo}/{run.key}", "since": run.started_at, "behind": line.get("run") or line.get("folder", ""), "command": line.get("command", "")} for run in runs if engine.qa_waits(run)]
    if as_json:
        print(json.dumps({"runs": [run_fields(run) for run in runs], "held": held, "skipped": skipped, "kept": kept, "unpushed": unpushed, "suite": line, "suite_waits": waits, "copies": copies}, indent=2))
        return
    for run in runs:
        step = run.current["id"] if run.current else "-"
        unread = " Has a note no build step has read." if run.unread_note else ""
        if run.on_hold:
            print(f"{'held':9} {run.repo}/{run.key} {step} {run.reason} Held for {ago(engine.clock() - run.held_since)}.{unread}")
            continue
        queued = f"answer queued, {where.state(run)}" if run.stands == "working" and run.queued_at else ""
        aside = f" On hold: {run.hold_reason}" if run.hold_reason else ""
        print(f"{run.label:9} {run.repo}/{run.key} {step} {queued or run.held or run.reason or run.pr}{aside}{unread}")
    for run in runs:
        if run.stands == "finished" and not (run.outcome or run.on_a_pr or run.independent) and (why := holds.get(run.pr)):
            print(f"unlanded {run.repo}/{run.key} {' '.join(why.split())}")
    for ref, why in kept.items():
        print(f"kept     {ref} {why}")
    for path, why in copies.items():
        print(f"kept     {path} {why}")
    for ref, left in unpushed.items():
        print(f"unpushed {ref} {left}")
    if held:
        print(f"held     new work items: {held}")
    if line:
        print(f"suite    {line['run'] or line['folder']} has run {line['command']} in the line for full test suites for {ago(time.time() - line['since'])}")
    for one in waits:
        behind = f", behind {one['behind']} with {one['command']}" if one["behind"] else ""
        print(f"waits    {one['run']} qa has waited {ago(engine.clock() - one['since'])} in the line for full test suites{behind}")
    if proposed := lead.pending(engine):
        print(f"proposed standing decisions: {len(proposed)}, see workshop decisions")
    if proposed := reconcile.pending(engine):
        print(f"proposed notes for siblings: {len(proposed)}, see workshop reconcile")
    if drafted := followups.waiting(engine):
        print(f"follow-up work items: {len(drafted)}, see workshop follow-ups")
    for work_item, reason in skipped.items():
        print(f"skipped  {work_item} {reason}")


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    show_status(engine, cfg, argv[-1] == "--json")


COMMANDS = {"status": Command("status [--json]", 0, command, reads=True, json=True)}
