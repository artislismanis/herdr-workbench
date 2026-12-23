"""The tick merges a finished run's draft where `without_me` allows it: land.md."""

from typing import Any

from ..doctor import Result
from ..engine import STOPS, Engine
from ..engine_base import CANCELLED, CI_MINUTES, DROPPED, LANDING, LANDING_HELD, MERGING, ci_state, unfinished
from ..events import ID, Event, Field
from ..launch import acts_of, repo_of
from ..merging import delivered, give_up, hold, landing_on, note_landing, tick_merge
from ..shell import Offline
from ..tools import HeadMoved, Shadowed
from ..without_me import allowed

EVENTS = {"landed_by_tick": Event("2026-12-23", "The tick merged the PR of a finished run.", {"pr": Field("the PR's URL", mark=ID)})}


def land(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> bool:
    """Whether this PR takes the repo's turn: a merge of it started, failed or still waits for checks."""
    entry, pr = engine.store.read(LANDING).get(url), engine.tools.pr_state(url)
    if pr["state"] != "OPEN":
        if not (entry and entry.get("sent")):  # finish_merges records that one
            note_landing(engine, url, None)
        return False
    if not (pr["isDraft"] or entry and entry.get("ready")):
        engine.holds[url] = "it has left draft with no mark from the tick, so it is left to the Lead"
        return False
    head, checks = engine.tools.checks(url)
    if not pr["isDraft"] and entry["ready"] != head:
        engine.holds[url] = "it was pushed to since the tick marked it ready, so it is left to the Lead"
        return False
    if entry and not entry["head"]:  # it set out
        if unfinished(checks):
            since = entry["since"] if entry.get("on") == head else engine.clock()
            if engine.clock() - since < CI_MINUTES * 60:
                note_landing(engine, url, "", on=head, since=since)
                return True
            note_landing(engine, url, head)
            give_up(engine, cfg, url, {"run": ""}, f"Its checks hadn't finished {CI_MINUTES} minutes after the tick started to wait for them.")
            return False
        note_landing(engine, url, "")  # the next wait is timed afresh
        if not pr["isDraft"] and ci_state(checks) == "failed":  # marked ready, so nothing else tells
            note_landing(engine, url, head)
            give_up(engine, cfg, url, {"run": ""}, "Checks failed once it was marked ready.")
            return False
    if entry and entry["head"] == head:
        if notice := engine.store.read(DROPPED).get(url):
            engine.holds[url] = f"its last merge failed at this commit: {notice['why']}"
        else:  # such as a tick killed in its wait
            engine.holds[url] = "the tick already tried this commit, so it is left to the Lead"
        return False
    kind, why = hold(engine, cfg, url, head)
    if kind and ci_state(checks) == "passed":
        engine.holds[url] = why
    if kind == "leave" and entry and not (entry["head"] or pr["isDraft"]):
        note_landing(engine, url, head)
        give_up(engine, cfg, url, {"run": ""}, f"The tick marked it ready and now leaves it: {why}.")
        return False
    if kind in ("wait", "held", "leave"):
        return False  # a refusal goes on, so the merge tells it
    note_landing(engine, url, head)
    try:
        tick_merge(engine, cfg, url, head)
    except STOPS as failed:
        note_landing(engine, url, "")  # first, so a read that fails below leaves it to be tried again
        now = engine.tools.pr_state(url, fresh=True)
        passing = isinstance(failed, (HeadMoved, Offline)) or now["state"] == "MERGED"
        if passing or not isinstance(failed, Shadowed) and hold(engine, cfg, url, engine.tools.checks(url)[0])[0] in ("wait", "held"):
            note_landing(engine, url, None if now["isDraft"] else "")
        else:
            note_landing(engine, url, engine.tools.checks(url)[0])
            give_up(engine, cfg, url, {"run": ""}, " ".join(str(failed).split()))
    return True


def doctor(cfg: dict[str, Any]) -> list[Result]:
    if "land" not in acts_of(cfg) and not any(allowed(cfg, name, "merge") for name in cfg.get("repos", {})):
        return []
    off = " and ".join(sorted({"land", "merge"} - acts_of(cfg)))
    return [Result("landing from the tick", True, note=f"off, as `[lead] act` leaves out {off}" if off else "on: the tick merges finished drafts where without_me allows")]


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    """Writes afresh why this tick holds each PR, so `workshop status` says no old reason."""
    if landing_on(cfg):
        start_merges(engine, cfg)
    engine.store.write(LANDING_HELD, engine.holds)
    engine.holds = {}


def start_merges(engine: Engine, cfg: dict[str, Any]) -> None:
    """At most one new merge in each repo. GitHub is read only for runs that pass on local state."""
    engine.tools.cool()
    tried, cancelled, saved = engine.store.read(LANDING), engine.store.read(CANCELLED), engine.store.all()
    for name in cfg["repos"]:
        if not allowed(cfg, name, "merge"):
            continue
        waiting = {url for url in engine.store.read(MERGING) if repo_of(cfg, url)[0] == name}
        runs = [r for r in saved if r.repo == name and r.pr and delivered(saved, name, r.pr) == r]
        for run in [r for r in runs if r.below or r.merge_after or r.pr in cancelled]:  # said from local state, so it costs no call
            engine.holds[run.pr] = cancelled.get(run.pr) or (f"it sits on {run.below}" if run.below else f"it merges only after: {run.merge_after}")
            runs.remove(run)
        runs.sort(key=lambda r: r.pr not in tried)  # one already set out on goes first
        while runs and not waiting:
            run = runs.pop(0)
            try:
                if land(engine, cfg, name, run.pr):
                    break
            except STOPS as failed:  # one PR that can't be read holds up no other
                engine.store.event(run, "check_failed", reason=f"landing {run.pr}: {failed}")
        for run in runs:  # those the tick didn't get to
            if run.pr not in waiting:
                engine.holds[run.pr] = "another merge in this repo goes first"
