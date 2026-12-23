"""The tick merges a finished run's draft where `without_me` allows it, and installs what it merged: land.md."""

from typing import Any

from .. import updates
from ..doctor import Result
from ..engine import STOPS, Engine
from ..engine_base import INSTALL_DUE, LANDING, LANDING_HELD, MERGING, ci_state, unfinished
from ..events import ID, Event, Field
from ..launch import acts_of, repo_of
from ..merging import LAST_FAILED, delivered, give_up, hold, landing_on, merge_stack, note_hold, note_landing, tick_merge
from ..shell import Offline, ToolError
from ..tools import HeadMoved
from ..without_me import allowed

EVENTS = {"landed_by_tick": Event("2026-12-23", "The tick merged the PR of a finished run.", {"pr": Field("the PR's URL", mark=ID)})}


def land(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> bool:
    """Whether this PR takes the repo's turn: a merge of it started, failed or still waits for checks."""
    entry, pr = engine.store.read(LANDING).get(url), engine.tools.pr_state(url)
    if pr["state"] != "OPEN":
        note_landing(engine, url, None)
        note_hold(engine, url, "")
        return False
    if not (pr["isDraft"] or entry):  # a person marked it ready
        note_hold(engine, url, "")
        return False
    head, checks = engine.tools.checks(url)
    number, urls = engine.tools.stack_layers(url) if engine.tools.in_stack(url) else (0, [url])
    if urls[-1] != url:  # a stack lands from its top
        return False
    seen = {layer: (head, checks) if layer == url else engine.tools.checks(layer) for layer in urls}
    heads = ",".join(found for found, _ in seen.values())
    if entry and not entry["head"]:  # it set out
        if any(unfinished(found) for _, found in seen.values()):
            return True
        if number and any(ci_state(found) == "failed" for _, found in seen.values()):  # marked ready, so nothing else tells
            give_up(engine, cfg, url, {"run": ""}, "Checks failed on the stack once it was marked ready.")
            note_landing(engine, url, heads)
            return False
    if entry and entry["head"] == heads:
        return False
    found = [hold(engine, cfg, layer, seen[layer][0], stacked=bool(number)) for layer in urls]
    green = all(ci_state(found_checks) == "passed" for _, found_checks in seen.values())
    note_hold(engine, url, next((why for kind, why in found if kind), "") if green else "")
    if entry and not (entry["head"] or pr["isDraft"]) and (left := next((why for kind, why in found if kind == "leave"), "")):
        give_up(engine, cfg, url, {"run": ""}, f"The tick marked it ready and now leaves it: {left}.")
        note_landing(engine, url, heads)
        return False
    if any(kind in ("wait", "held", "leave") for kind, _ in found):
        return False  # a refusal goes on, so the merge tells it
    note_landing(engine, url, heads)
    try:
        if number:
            if not merge_stack(engine, cfg, url, number, {layer: found for layer, (found, _) in seen.items()}):
                note_landing(engine, url, "")
        else:
            tick_merge(engine, cfg, url, head)
    except STOPS as failed:
        note_landing(engine, url, "")  # first, so a read that fails below leaves it to be tried again
        now = engine.tools.pr_state(url, fresh=True)
        if isinstance(failed, (HeadMoved, Offline)) or hold(engine, cfg, url, engine.tools.checks(url)[0], stacked=bool(number))[0] in ("wait", "held"):
            note_landing(engine, url, None if now["isDraft"] else "")
        else:
            give_up(engine, cfg, url, {"run": ""}, " ".join(str(failed).split()))
            note_landing(engine, url, heads if number else engine.tools.checks(url)[0])
    return True


def doctor(cfg: dict[str, Any]) -> list[Result]:
    if "land" not in acts_of(cfg) and not any(allowed(cfg, name, "merge") for name in cfg.get("repos", {})):
        return []
    off = " and ".join(sorted({"land", "merge"} - acts_of(cfg)))
    return [Result("landing from the tick", True, note=f"off, as `[lead] act` leaves out {off}" if off else "on: the tick merges finished drafts where without_me allows")]


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    """At most one new merge in each repo. GitHub is read only for runs that pass on local state."""
    if not landing_on(cfg):
        return
    engine.tools.cool()
    tried = engine.store.read(LANDING)
    for name in cfg["repos"]:
        if not allowed(cfg, name, "merge"):
            continue
        if waiting := [url for url in engine.store.read(MERGING) if repo_of(cfg, url)[0] == name]:
            for url, why in engine.store.read(LANDING_HELD).items():  # an older reason may no longer be true
                if url not in waiting and repo_of(cfg, url)[0] == name and not why.startswith(LAST_FAILED):
                    note_hold(engine, url, "another merge in this repo goes first")
            continue
        runs = [r for r in engine.store.all() if r.repo == name and r.pr and delivered(engine, name, r.pr) == r]
        for run in [r for r in runs if r.below or r.merge_after]:  # said from the run alone, so it costs no call
            note_hold(engine, run.pr, f"it sits on {run.below}" if run.below else f"it merges only after: {run.merge_after}")
            runs.remove(run)
        for run in sorted(runs, key=lambda r: r.pr not in tried):  # one already set out on goes first
            try:
                if land(engine, cfg, name, run.pr):
                    break
            except STOPS as failed:  # one PR that can't be read holds up no other
                engine.store.event(run, "check_failed", reason=f"landing {run.pr}: {failed}")


def tick_last(engine: Engine, cfg: dict[str, Any]) -> bool:
    """Installs what the tick merged, once `main` passes. Whether it ran an install, so the tick does nothing after it."""
    state = engine.store.read(INSTALL_DUE)
    if not state.get("due") or not landing_on(cfg):
        return False
    try:
        updates.git(updates.CHECKOUT, "fetch", "--quiet", "origin", "main")
        tip = updates.git(updates.CHECKOUT, "rev-parse", "origin/main")
    except ToolError as failed:  # the next tick fetches again
        print(f"install: {failed}")
        return False
    if tip == state.get("failed"):
        return False
    engine.store.write(INSTALL_DUE, state | {"failed": tip})  # first, so an install cut off isn't run again
    try:
        said = updates.update(engine.store, engine.tools, updates.CHECKOUT, updates.LINK, agents=False)
    except (updates.Waiting, Offline):
        engine.store.write(INSTALL_DUE, state)
        return False
    except STOPS as failed:
        engine.store.note("workshop", "update", "check_failed", reason=f"installing {tip[:7]}: {failed}")
        engine.tools.notify(f"Workshop: {tip[:7]} wasn't installed", str(failed))
        return True
    engine.store.write(INSTALL_DUE, {})
    print(said)
    return True
