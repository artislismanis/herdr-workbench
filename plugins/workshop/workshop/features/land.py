"""The tick merges a finished run's draft where `without_me` allows it, and installs what it merged: land.md."""

from typing import Any

from .. import updates
from ..engine import STOPS, Engine
from ..engine_base import INSTALL_DUE, LANDING, MERGING, ci_state, unfinished
from ..events import ID, Event, Field
from ..launch import acts_of, repo_of
from ..merging import give_up, in_the_way, merge_stack, note_landing, tick_merge
from ..shell import Offline, ToolError
from ..store import Run
from ..tools import HeadMoved, sets_checks
from ..without_me import allowed, merge_check, review_hold

EVENTS = {"landed_by_tick": Event("2026-12-23", "The tick merged the PR of a finished run.", {"pr": Field("the PR's URL", mark=ID)})}


def delivered(engine: Engine, name: str, url: str) -> Run | None:
    """The finished run that delivered the PR."""
    return next((r for r in engine.store.all() if r.repo == name and r.pr == url and r.status == "done" and not (r.landed or r.held or r.on_a_pr or r.independent or r.preparing)), None)


def unfit(engine: Engine, cfg: dict[str, Any], name: str, url: str, head: str, checks: list[dict[str, str]], cell: str) -> bool:
    """Whether this PR waits, or is left to the Lead. Nothing is said of it."""
    run, pr = delivered(engine, name, url), engine.tools.pr_state(url)
    if not run or in_the_way(engine, cfg, url, pr, head, checks) or review_hold(engine, name, url, cell, head):
        return True
    if "dependabot" in (pr.get("author") or {}).get("login", ""):
        return True
    gap = engine.tools.against_base(url, head)
    files = gap.get("files")
    if files is None or gap["mergeable"] == "CONFLICTING" or any(sets_checks(path) or path.startswith(".github/") for path in files):
        return True
    return bool(engine._release_steps(run, pr)[0])


def land(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> bool:
    """Whether this PR takes the repo's turn: a merge of it started, failed or still waits for checks."""
    entry, pr = engine.store.read(LANDING).get(url), engine.tools.pr_state(url)
    if pr["state"] != "OPEN":
        note_landing(engine, url, None)
        return False
    if not (pr["isDraft"] or entry):  # a person marked it ready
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
    why, cells = merge_check(engine, cfg, name, url)
    if why or any(unfit(engine, cfg, name, layer, *seen[layer], cell) for layer, cell in zip(urls, cells, strict=True)):
        return False
    note_landing(engine, url, heads)
    try:
        if number:
            if not merge_stack(engine, cfg, url, number, {layer: found for layer, (found, _) in seen.items()}):
                note_landing(engine, url, "")
        else:
            tick_merge(engine, cfg, url, head, lambda: "" if delivered(engine, name, url) and not review_hold(engine, name, url, cells[0], head) else "its run or its reviews changed")
    except STOPS as failed:
        note_landing(engine, url, "")  # first, so a read that fails below leaves it to be tried again
        now = engine.tools.pr_state(url, fresh=True)
        if isinstance(failed, (HeadMoved, Offline)) or in_the_way(engine, cfg, url, now, *engine.tools.checks(url)):
            note_landing(engine, url, None if now["isDraft"] else "")
        else:
            give_up(engine, cfg, url, {"run": ""}, " ".join(str(failed).split()))
            note_landing(engine, url, heads if number else engine.tools.checks(url)[0])
    return True


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    """At most one new merge in each repo. GitHub is read only for runs that pass on local state."""
    if "merge" not in acts_of(cfg):
        return
    engine.tools.cool()
    tried = engine.store.read(LANDING)
    for name in cfg["repos"]:
        if not allowed(cfg, name, "merge") or any(repo_of(cfg, url)[0] == name for url in engine.store.read(MERGING)):
            continue
        runs = [r for r in engine.store.all() if r.repo == name and r.pr and delivered(engine, name, r.pr) == r and not (r.below or r.merge_after)]
        for run in sorted(runs, key=lambda r: r.pr not in tried):  # one already set out on goes first
            try:
                if land(engine, cfg, name, run.pr):
                    break
            except STOPS as failed:  # one PR that can't be read holds up no other
                engine.store.event(run, "check_failed", reason=f"landing {run.pr}: {failed}")


def tick_last(engine: Engine, cfg: dict[str, Any]) -> bool:
    """Installs what the tick merged, once `main` passes. Whether it ran an install, so the tick does nothing after it."""
    state = engine.store.read(INSTALL_DUE)
    if not state.get("due") or "merge" not in acts_of(cfg):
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
