"""The tick merges a finished run's draft where `without_me` allows it: land.md."""

from typing import Any

from ..doctor import Result
from ..engine import STOPS, Engine
from ..engine_base import CANCELLED, CI_MINUTES, DROPPED, LANDING, LANDING_HELD, MERGING, VERDICTS, ci_state, unfinished
from ..events import ID, Event, Field
from ..launch import acts_of, repo_of
from ..merging import UNREAD, StackChanged, delivered, give_up, hold_green, hold_stack, in_its_stack, judge, landing_on, local_hold, look_again, note_landing, read_layers, tick_merge, unread
from ..shell import Offline
from ..tools import HeadMoved, Shadowed
from ..store import Run
from ..without_me import allowed, pr_cell

EVENTS = {"landed_by_tick": Event("2026-12-23", "The tick merged the PR of a finished run.", {"pr": Field("the PR's URL", mark=ID)})}


def land(engine: Engine, cfg: dict[str, Any], layers: list[str]) -> bool:
    """Whether this PR, or this whole stack with its top last, takes the repo's turn: a merge of it started, failed or still waits for checks."""
    url, landing = layers[-1], engine.store.read(LANDING)
    entry = landing.get(url)

    def left(layer: str, why: str, kind: str = "leave") -> bool:
        judge(engine, layers, kind, in_its_stack(layers, layer, why))
        for held in layers:  # each needs a line, and a reason of its own from start_merges stays
            engine.holds.setdefault(held, in_its_stack(layers, layer, why))
        return False

    for layer in layers if not entry else []:  # before any read of GitHub
        kind, why = local_hold(engine, cfg, layer)
        if kind:
            return left(layer, why, kind)
    seen = read_layers(engine, layers)
    if seen[url].state != "OPEN":
        if not (entry and entry.get("sent")):  # finish_merges records that one
            note_landing(engine, url, None)
        return False
    marks = {layer: at.ready for layer, at in seen.items() if not at.draft}
    for layer, mark in marks.items():
        if not mark:
            return left(layer, "it has left draft with no mark from the tick, so it is left to the Principal")
    heads = {layer: at.head for layer, at in seen.items()}
    checks = [check for at in seen.values() for check in at.checks]
    for layer, mark in marks.items():
        if mark != heads[layer]:
            return left(layer, "it was pushed to since the tick marked it ready, so it is left to the Principal")

    def tried() -> None:
        for layer, head in heads.items():
            note_landing(engine, layer, head)

    ended = {"run": "", "tick": True, "from": heads[url], "stack": heads}
    now_at = " ".join(heads.values())
    if entry and not entry["head"]:  # it set out
        if unfinished(checks):
            since = entry["since"] if entry.get("on") == now_at else engine.clock()
            if engine.clock() - since < CI_MINUTES * 60:
                note_landing(engine, url, "", on=now_at, since=since)
                judge(engine, layers, "wait", "its checks haven't passed")
                return True
            tried()
            give_up(engine, cfg, url, ended, f"Its checks hadn't finished {CI_MINUTES} minutes after the tick started to wait for them.")
            return False
        note_landing(engine, url, "")  # the next wait is timed afresh
        if marks and ci_state(checks) == "failed":  # marked ready, so nothing else tells
            tried()
            give_up(engine, cfg, url, ended, "Checks failed once it was marked ready.")
            return False
    marked = {layer: noted for layer in layers if (noted := landing.get(layer, {}).get("head"))}
    if marked and marked.items() <= heads.items():  # a layer with no mark opens no new try
        tried()
        notices = engine.store.read(DROPPED)  # none after such as a tick killed in its wait
        told = next((layer for layer in reversed(layers) if layer in notices), "")
        why = f"its last merge failed at this commit: {notices[told]['why']}" if told else "the tick already tried this commit, so it is left to the Principal"
        return left(told or url, why)
    kind, why = hold_stack(engine, cfg, heads)
    if kind:
        judge(engine, layers, kind, why)
        hold_green(engine, {layer: at.checks for layer, at in seen.items()}, why)
    if kind == "leave" and entry and not entry["head"] and marks:
        tried()
        give_up(engine, cfg, url, ended, f"The tick marked it ready and now leaves it: {why}.")
        return False
    if kind in ("wait", "held", "leave"):
        return False  # a refusal goes on, so the merge tells it
    tried()
    try:
        tick_merge(engine, cfg, url, heads)
    except StackChanged as failed:
        give_up(engine, cfg, url, ended, str(failed))
    except STOPS as failed:
        look_again(engine, layers)  # first, so a read that fails below leaves it to be tried again
        now = engine.tools.pr_state(url, fresh=True)
        passing = isinstance(failed, (HeadMoved, Offline)) or now["state"] == "MERGED"
        if passing or not isinstance(failed, Shadowed) and hold_stack(engine, cfg, {layer: engine.tools.checks(layer)[0] for layer in layers})[0] in ("wait", "held"):
            note_landing(engine, url, None if now["isDraft"] else "")
        else:
            tried()
            give_up(engine, cfg, url, ended, " ".join(str(failed).split()))
    return True


def doctor(cfg: dict[str, Any]) -> list[Result]:
    if "land" not in acts_of(cfg) and not any(allowed(cfg, name, "merge") for name in cfg.get("repos", {})):
        return []
    off = " and ".join(sorted({"land", "merge"} - acts_of(cfg)))
    return [Result("landing from the tick", True, note=f"off, as `[lead] act` leaves out {off}" if off else "on: the tick merges finished drafts where without_me allows")]


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    """Writes afresh why this tick holds each PR, so `workshop status` and the board say no old reason."""
    cells = start_merges(engine, cfg) if landing_on(cfg) else {}
    engine.store.write(LANDING_HELD, engine.holds)
    engine.store.write(VERDICTS, {"at": engine.clock(), "prs": engine.verdicts, "cells": cells})
    engine.holds, engine.verdicts = {}, {}


def rate(engine: Engine, cfg: dict[str, Any], name: str, run: Run, last: dict[str, str]) -> dict[str, str]:
    """The cell of the run's PR by its URL, from the labels as they are now. Where they can't be read, the one saved last."""
    try:
        return {run.pr: pr_cell(engine, cfg, name, run.pr)[1]}
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"rating {run.pr}: {failed}")
        return {run.pr: last[run.pr]} if run.pr in last else {}


def start_merges(engine: Engine, cfg: dict[str, Any]) -> dict[str, str]:
    """At most one new merge in each repo, and the cell of each finished PR there. Past the labels, GitHub is read only for runs that pass on local state."""
    engine.tools.cool()
    tried, cancelled, saved = engine.store.read(LANDING), engine.store.read(CANCELLED), engine.store.all()
    found, cells = engine.store.read(VERDICTS), {}
    before = found.get("prs", {})

    for name in cfg["repos"]:
        if not allowed(cfg, name, "merge"):
            continue
        waiting = {layer for url, entry in engine.store.read(MERGING).items() if repo_of(cfg, url)[0] == name for layer in entry.get("stack", [url])}
        runs = [r for r in saved if r.repo == name and r.pr and delivered(saved, name, r.pr) == r]
        for run in runs:  # held ones too, as a hold stops the merge rule before it reads labels
            cells |= rate(engine, cfg, name, run, found.get("cells", {}))
        for run in [r for r in runs if r.below or r.merge_after or r.pr in cancelled]:  # said from local state, so it costs no call
            engine.holds[run.pr] = cancelled.get(run.pr) or (f"it sits on {run.below}" if run.below else f"it merges only after: {run.merge_after}")
            judge(engine, [run.pr], "held", engine.holds[run.pr])
            runs.remove(run)
        runs.sort(key=lambda r: r.pr not in tried)  # one already set out on goes first
        while runs and not waiting:
            run = runs.pop(0)
            try:
                layers = engine.tools.open_stack(run.pr) or [run.pr]
                runs = [r for r in runs if r.pr not in layers]  # a stack is looked at once
                if land(engine, cfg, layers):
                    break
            except STOPS as failed:  # one PR that can't be read holds up no other
                engine.store.event(run, "check_failed", reason=f"landing {run.pr}: {failed}")
                judge(engine, [run.pr], *unread(engine, run.pr, failed))
        for run in runs:  # those the tick didn't get to
            if run.pr not in waiting:
                engine.holds[run.pr] = "another merge in this repo goes first"
                last = before.get(run.pr, {})  # a PR left to you or a failed read stands: features/land.md
                kept = last.get("kind") in ("leave", "refuse") or last.get("why", "").startswith(UNREAD)
                judge(engine, [run.pr], *((last["kind"], last["why"]) if kept else ("wait", engine.holds[run.pr])))
    return cells
