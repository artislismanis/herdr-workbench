"""Merging a PR on your go: only the commit you were shown, and only where its base can't have changed what its checks saw.

A PR whose files changed on its base since its checks ran has the base merged into it first. A draft marked ready may start checks of its own.
Checks can take an hour, so either way the merge waits in MERGING and the tick finishes it. A wait for the second kind has "ready" set, and features/merge_wait.py looks at it first.
A PR below it in a GitHub stack that's behind stops the merge, as workshop updates only the one you named.
Your go covers the code you saw. A PR turned back into a draft, or with a run at work on it, loses it, and so does one whose run went back to work.
"""

import json
import re
from collections.abc import Callable, Iterable
from contextlib import suppress
from functools import cache, partial
from itertools import takewhile
from pathlib import Path
from typing import Any, NamedTuple

from . import basewatch, tools
from .boardview import Landing
from .checkouts import mark_merged
from .engine import STOPS, Engine, ci_state
from .engine_base import CANCELLED, CI_MINUTES, CI_SETTLE, DROPPED, FAILED_CHECKS, LANDED, LANDING, MERGE_HEADS, MERGE_ROUNDS, MERGES, MERGING, READY_POLL, UPDATES, UPDATES_CHECKED, UPDATES_POLL, VERDICTS, end_go, listed_prs, merge_heads, unfinished
from .finishing import on_its_own
from .launch import acts_of, begin_fix_conflict, repo_of, unlocked
from .pipeline import RISKS, SIZES
from .shell import Offline, ToolError, passes
from .store import Run, Store, read_state
from .tools import owner_repo, sets_checks
from .without_me import DUE, NO_VERDICT, RUNNING, allowed, alone, merge_check, merge_refusal, not_ready, pr_cell, reply_pushes, review_hold, skips_review

UNREAD = "it can't be read: "  # starts the verdict on a PR whose look failed: features/land.md


class Updating(str):
    """What a merge says where it merged nothing yet, as it waits for checks: on a branch brought up to date, or started by leaving draft."""


class StackChanged(ToolError):
    """Ends a stack merge of the tick, whose stack is no longer the one it read. Every layer is marked as tried."""


class BaseMoved(ToolError):
    """Ends one try of a merge whose base changed within the target of the go, as when the PR below merges. All that try weighed was for another base."""

    def __init__(self, url: str, head: str, target: dict[str, Any] | None) -> None:
        super().__init__(f"{url} isn't merged: its base keeps changing. Merge it again once that stops.")
        self.head, self.target = head, target


class Layer(NamedTuple):
    """One PR as the tick read it. ready is the head the tick marked ready, if it did."""

    head: str
    checks: list[dict[str, str]]
    state: str
    draft: bool
    ready: str | None


def head_moved(engine: Engine, repo: str, url: str, approved: str, head: str) -> tools.HeadMoved:
    refusal = tools.HeadMoved(url, approved, head)
    log_refusal(engine, repo, refusal)
    return refusal


def log_refusal(engine: Engine, repo: str, refusal: tools.HeadMoved) -> None:
    engine.store.note(repo, key_of(engine, refusal.url), "merge_refused", pr=refusal.url, approved=refusal.approved, head=refusal.head)


def key_of(engine: Engine, url: str) -> str:
    """What the PR's events are logged under."""
    return next((r.key for r in engine.store.all() if r.pr == url), "merge")


def saved_under(engine: Engine, url: str) -> str:
    """The PR whose saved merge lands this one: the top of the stack that waits, or else this PR."""
    return next((top for top, entry in engine.store.read(MERGING).items() if url in entry.get("stack", {})), url)


def end_ticks(engine: Engine, named: dict[str, str | None]) -> None:
    """A go you give ends the saved merge of the tick where it names the head on GitHub, or with None whatever head is there: features/land.md.

    Every head is read before any merge ends, so a go that can't reach GitHub changes nothing.
    """
    saved, heads = engine.store.read(MERGING), {}
    for url in named:
        if saved.get(saved_under(engine, url), {}).get("tick"):
            try:
                heads[url] = engine.tools.checks(url)[0]
            except Offline as failed:
                raise Offline(f"{url}: your go isn't taken, so give it again once GitHub answers. {failed}") from failed
    for url, head in heads.items():
        if (sha := named[url]) is None or names(sha, head):
            top = saved_under(engine, url)
            drop(engine, top)
            look_again(engine, saved.get(top, {}).get("stack", [top]))


def read_by_name(engine: Engine, cfg: dict[str, Any], url: str, pr: dict[str, Any]) -> tuple[Any, ...]:
    """What look_alikes() takes for a merge: the clone, the base of the PR, the foot of its stack and the branch of each run on it."""
    table = cfg["repos"][repo_of(cfg, url)[0]]
    base = pr["baseRefName"]
    foot = basewatch.base_of(engine, url, base, table.get("base", "main"))
    return (Path(table["path"]).expanduser(), base, foot, *(r.branch for r in engine.store.all() if r.pr == url))


def merge(engine: Engine, cfg: dict[str, Any], url: str, sha: str = "", run: str = "", tries: int = 3, tick: dict[str, str] | None = None, reviewed: str = "", bound: dict[str, Any] | None = None) -> str:
    """With admin override where the repo's table says merge = "admin", so you can merge alone. GitHub records who.

    Only the commit at sha, the one you were shown, or workshop's own update of it. Without sha, the one its checks are read at here.
    A PR that needs its base first isn't merged: its branch is brought up to date, and this says Updating. run is the run whose listed PR this is.
    Your go is also the go to leave draft, so a draft is marked ready before anything else is asked of it.
    A draft that needs no update always waits for the checks that starts, so this says Updating too.
    tick is given for a merge the tick starts: the head of each layer that lands, foot first, which is this PR alone outside a stack. reviewed is as in hold(). bound is as in attempt().
    Where your go leaves draft and then merges nothing, the PR goes back to draft.
    """
    url, left = url.rstrip("/"), {}
    try:
        try:
            said = attempt(engine, cfg, url, sha, run, tries, tick, left, reviewed, bound)
        except BaseMoved as moved:
            said = attempt(engine, cfg, url, moved.head, run, tries, tick, left, reviewed, moved.target)
    except STOPS as refused:
        still = back_to_draft(engine, url) if left.get("ready") else ""
        if "was" in left:  # last, so a kill before it leaves the entry for the tick to tell of
            drop(engine, url)
            if left["was"]:
                engine.store.write(MERGING, engine.store.read(MERGING) | {url: left["was"]})
        if still:
            raise ToolError(f"{refused}{still}") from refused
        raise
    if left and isinstance(said, Updating) and (entry := engine.store.read(MERGING).get(url)):
        wait_for(engine, url, entry | {"drafted": True})  # one that gives up later puts it back too
    return said


def back_to_draft(engine: Engine, url: str) -> str:
    """Nothing, or why GitHub wouldn't take the PR back to draft."""
    try:
        engine.tools.mark_draft(None, url)
    except STOPS as failed:
        return f" It couldn't be put back to draft: {failed}"
    for run in engine.store.all():
        if run.pr == url and engine.delivered(run) and run.opened:  # a tick saw it out of draft, and its review starts only on a draft
            run.opened = False
            engine.save(run)
    return ""


def attempt(engine: Engine, cfg: dict[str, Any], url: str, sha: str, run: str, tries: int, tick: dict[str, str] | None, left: dict[str, Any], reviewed: str = "", bound: dict[str, Any] | None = None) -> str:
    """One merge(). Where your go takes the PR out of draft, left gets `ready`, and `was`, the entry its saved merge replaced.

    bound is the target of the go where it was read before this, as for a listed PR or a second try, which is no new go.
    """
    if not tick:
        end_ticks(engine, {url: sha or None})
    repo = repo_of(cfg, url)[0]
    forget_drop(engine, url)  # this is a new go
    head, checks = engine.tools.checks(url)
    held = engine.store.read(MERGING).get(url)
    if not tick and held and held.get("tick"):  # your go names another commit, also where the tick's update made the head
        raise head_moved(engine, repo, url, sha, head)
    updated = bool(held) and head != held["from"] and carries(engine, cfg, url, held, head)
    pending = held if held and (updated or head == held["from"]) else None  # else someone pushed, so this is a new go
    if sha and not names(sha, head) and not (pending and names(sha, pending["approved"])):
        raise head_moved(engine, repo, url, sha, head)
    admin = skips_review(engine, cfg, repo, url, pending)
    from .features import second_check

    checked = (pending.get("fixed") or pending["approved"]) if pending else ""  # a clean update keeps the check of this one
    if alone(engine, pending) and (why := second_check.refusal(engine, cfg, repo, url, head, checked)):
        raise ToolError(why)
    pr, usual, heads = engine.tools.pr_state(url), cfg["repos"][repo].get("base", "main"), (tick or {}) | {url: head}
    if engine.person and pending and not bound:
        pending = take_over(engine, url, pending, head, target_of(engine, url, pr["baseRefName"], usual))
    go = {} if tick else pending or {"target": bound or target_of(engine, url, pr["baseRefName"], usual)}
    ready = bool(pending and pending.get("ready"))
    level = bool(pending and pending.get("level"))  # its head may never move
    if pending and (not (ready or level) and head == pending["from"] or ci_state(checks) != "failed" and not settled(engine, cfg, url, pending, checks, pr["baseRefName"])):
        doing = "waiting for the checks that leaving draft started" if ready else f"being brought up to date with {pending['branch']}"
        return Updating(f"{url} is {doing}. It merges once its checks pass.")
    for layer in heads:
        engine.tools.look_alikes(*read_by_name(engine, cfg, layer, pr if layer == url else engine.tools.pr_state(layer)))
    if why := basewatch.refusal(engine, url, pr, head, usual, checks):
        raise ToolError(why)
    if tick and (said := held_back(url, hold_stack(engine, cfg, heads, reviewed))):  # before any layer leaves draft or its branch is updated
        return said
    drafts = [layer for layer, at in reread(engine, heads).items() if at.draft] if len(heads) > 1 else [url] if pr["isDraft"] else []

    def unready() -> str:
        return not_ready(engine, url, admin) if alone(engine, pending) or not admin and pr["reviewDecision"] != "APPROVED" else ""

    def on_target(branch: str) -> dict[str, Any]:
        """The target the PR has now. Raises where the go was for another, or where its base isn't the one read above."""
        now = target_of(engine, url, branch, usual)
        if why := off_target(go, now):
            raise ToolError(f"{url} isn't merged. {why}")
        if branch != pr["baseRefName"]:
            raise BaseMoved(url, head, go.get("target"))
        return now

    def weigh() -> tuple[Any, ...]:
        gap = engine.tools.against_base(url, head)
        aim = {} if tick else on_target(gap["branch"])  # before the PR leaves draft or its branch is updated
        base = proving(engine, cfg, repo, url, gap["branch"], pending)
        return gap, base, required_by(engine, repo, url, base), basewatch.catch_up(engine, repo, url, head, checks, gap), aim

    early = (unready(), weigh()) if drafts and not tick else None  # docs/how-to/deploy.md, "Drafts": few reads after it leaves draft
    if early:
        gap, left["was"] = early[1][0], engine.store.read(MERGING).get(url)
        entry = {"approved": head, "from": head, "base": gap["base"], "branch": gap["branch"], "checks": [c["name"] for c in checks], "since": engine.clock(), "rounds": 0, "run": run or (held or {}).get("run", ""), "ready": True, "drafted": True, "target": early[1][4]} | go_of(engine, pending)
        engine.store.write(MERGING, engine.store.read(MERGING) | {url: entry})
    for draft in drafts:  # here, as GitHub refuses a draft only at the merge itself, after any update and its checks
        try:
            engine.tools.mark_ready(None, draft)
        except ToolError as failed:  # the same class, so the tick still tries an Offline one again
            raise type(failed)(f"{draft} is a draft and couldn't be marked ready, so it isn't merged: {failed}") from failed
        if tick:
            mark_landing(engine, draft, ready=heads[draft])
        else:
            left["ready"] = True
    if drafts and len(heads) > 1:  # finish_merge waits for the checks of every layer, started or not
        wait_for(engine, url, {"approved": head, "from": head, "branch": pr["baseRefName"], "checks": [], "since": engine.clock(), "rounds": 0, "run": "", "ready": True, "tick": True, "stack": heads} | go_of(engine, pending))
        return Updating(f"Marked the stack of #{url.rsplit('/', 1)[-1]} ready. It merges once the checks of each layer pass.")
    why = early[0] if early else unready()
    if alone(engine, pending):
        if why:
            raise ToolError(f"{url} isn't merged: {why}. `admin` in repos.{repo}.without_me skips a missing review alone, for the cells it lists.")
    elif why:
        if pending and not ready and why.endswith("isn't approved"):
            raise ToolError(f"{url} isn't approved: bringing it up to date may have dismissed the approval. Approve it again on GitHub, then merge.")
        raise ToolError(f'{why}. merge = "admin" in its repo\'s table merges it without.')
    # Admin override skips GitHub's own rules, so these stand in for them.
    if ci_state(checks) == "failed":
        raise ToolError(f"{url} has checks failed. Merge once they pass.")
    if below := next((r.below for r in engine.store.all() if r.pr == url and r.below), ""):
        raise ToolError(f"{url} sits on the PR for {below}. Merge that one first.")
    if order := next((r for r in engine.store.all() if r.pr == url and r.merge_after), None):
        raise ToolError(f"{order.key} merges only after: {order.merge_after} Once that's true, clear it with workshop merge-after {order.repo}/{order.key}.")
    if threads := engine.tools.open_threads(url):
        raise ToolError(f"{url} has {threads} open thread{'s' * (threads > 1)}. Resolve them first.")
    if stale := engine.tools.stale_below(url):  # before any update, as GitHub would merge it along with this one
        lower, count = stale["url"], stale["behind"]
        way = f"M on it, or workshop merge {lower}, brings it up to date, then merges it and any below it once its checks pass. Then M here merges the rest."
        raise ToolError(f"{url} isn't merged: {lower}, below it in the stack, is {count} commit{'s' * (count > 1)} behind {stale['branch']}. {way}")
    gap, base, required, needs, aim = early[1] if early else weigh()
    if unfinished(waited_for(checks, required)):
        raise ToolError(f"{url} has checks pending. Merge once they pass.")
    if early and not needs:
        entry |= {"since": engine.clock()}
        wait_for(engine, url, entry)
        look_soon(engine, repo, url, entry)
        return Updating(f"Marked #{url.rsplit('/', 1)[-1]} ready. The merge waits for its checks, and goes in by itself once they pass.")
    if pr["isDraft"] and not needs:  # the checks above were read before it left draft
        with unlocked():  # the wait is long, so others take their turn
            started = ready_checks(engine, repo, url, head, checks)
        if said := moved_on(engine, repo, url, head):
            return said
        if why := basewatch.refusal(engine, url, pr, head, usual, None if started else checks):
            raise ToolError(why)
        gap = engine.tools.against_base(url, head)  # the base can move during that wait
        needs = basewatch.catch_up(engine, repo, url, head, checks, gap)
        if started:
            wait_for(engine, url, {"approved": head, "from": head, "base": gap["base"], "branch": gap["branch"], "checks": [c["name"] for c in started], "since": engine.clock(), "rounds": 0, "run": run or (held or {}).get("run", ""), "ready": True, "tick": True} | go_of(engine, pending))
            return Updating(f"Marked #{url.rsplit('/', 1)[-1]} ready, which started checks. It merges once they pass.")
    if needs:
        if tick and engine.tools.in_stack(url):  # hold() leaves it to the Principal at the next look
            return Updating(f"{url} waits: it is behind {gap['branch']}.")
        said = update(engine, repo, url, head, checks, needs, pending, run or (held or {}).get("run", ""), cfg)
        if entry := engine.store.read(MERGING).get(url):
            wait_for(engine, url, entry | ({"tick": True} if tick else {"target": entry.get("target") or aim}))
        return said
    if required is None and (not checks or alone(engine, pending)):
        raise ToolError(f"{url} isn't merged: workshop can't read which checks {base} requires{'. That merge is yours to make' if checks else ', and none has reported. Merge once they pass'}.")
    if missing := sorted((required or set()) - {c["name"] for c in checks}):  # after the draft wait and the update, as either can start one
        raise ToolError(f"{url} has checks pending: {base} requires {', '.join(missing)}, not started yet. Merge once they pass.")
    if cfg["repos"][repo].get("commands", {}).get("touched"):  # qa ran only some tests, so CI alone proves the rest
        if not required:
            why = f"workshop can't read which checks {base} requires" if required is None else f"{base} requires no check"
            raise ToolError(f"{url} isn't merged: {why}, and qa left the full suite to CI. Fix that on GitHub, or merge there.")
        if unproven := unproven_by(checks, required):
            raise ToolError(f"{url} isn't merged: {', '.join(unproven)} hasn't passed, and qa left the full suite to CI. Merge once it does.")
    for layer in engine.tools.open_below(url) if base != gap["branch"] else []:  # they land with it
        found = engine.tools.checks(layer["html_url"])[1]
        if unproven := unproven_by(found, required) or sorted({c["name"] for c in waited_for(found, required) if unfinished([c])}):
            raise ToolError(f"{url} isn't merged: {', '.join(unproven)} hasn't passed on {layer['html_url']}, which merges with it. Merge once it does.")
    going = sorted({c["name"] for c in checks if unfinished([c])})
    # The target is read before the merge, which can close its stack. A go is held to it again, as close to the merge as it gets.
    if tick:
        target = basewatch.base_of(engine, url, gap["branch"], usual)
    else:
        engine.tools.cool()
        target = on_target(engine.tools.pr_state(url)["baseRefName"])["onto"]
    if tick and (said := held_back(url, hold_stack(engine, cfg, heads, reviewed))):  # again, as close to the merge as it gets
        return said
    if len(heads) > 1:  # GitHub is given the head of the top one alone
        reread(engine, heads)
    files = gap.get("files") if target == gap["branch"] else None  # a stack lands files this never read
    if tick:  # so it's still recorded where GitHub can't be read once the call is made
        for layer, at in heads.items():
            mark_landing(engine, layer, sent={"head": at, "target": target, "files": files})
    try:
        engine.tools.merge(url, admin, head)
    except tools.HeadMoved as refusal:
        if tick:
            unsend(engine, heads)
        log_refusal(engine, repo, refusal)
        raise
    except ToolError as refused:  # GitHub can still be settling the merge before this one, so everything is looked at again
        if not (tick and engine.tools.pr_state(url, fresh=True)["state"] == "MERGED"):  # a 502 can follow the merge itself
            if tick:
                unsend(engine, heads)
            if tries <= 1 or "Base branch was modified" not in str(refused):
                raise
            engine.wait(READY_POLL)
            return attempt(engine, cfg, url, head, run, tries - 1, tick, left, reviewed, go.get("target"))
    for layer, at in heads.items():
        record_merge(engine, repo, layer, at, target, files)
        if tick:  # only here, as a merge another made during the wait is not the tick's
            landed_by_tick(engine, repo, layer)
    if going:
        engine.store.note(repo, key_of(engine, url), "merged_early", pr=url, checks=going)
    if held and not held["run"]:  # a listed PR's stays, so the tick still tells its run
        drop(engine, url)
    for layer in heads:
        land_now(engine, layer)
    return f"Merged {url}" + (" with admin override." if admin else ".") + (f" Still going, and not required: {', '.join(going)}." if going else "")


def look_soon(engine: Engine, repo: str, url: str, entry: dict[str, Any]) -> None:
    """Has a process of its own look at the saved merge once CI_SETTLE has passed. Where it can't start, the tick finishes the merge."""
    try:
        on_its_own("merge-wait", url, str(entry["since"]))
    except OSError as failed:
        engine.store.note(repo, key_of(engine, url), "check_failed", reason=f"starting the wait for the checks of {url}, which the next tick looks at instead: {failed}")


def held_back(url: str, found: tuple[str, str]) -> str:
    """What merge() says of hold(). A refusal is raised, so it is told."""
    kind, why = found
    if kind == "refuse":
        raise ToolError(f"{url} isn't merged: {why}.")
    return Updating(f"{url} waits: {why}.") if kind else ""


def record_merge(engine: Engine, repo: str, url: str, head: str, target: str, files: list[str] | None) -> None:
    engine.store.write(LANDED, read_state(engine.store, LANDED) | {url: head})
    basewatch.record(engine, repo, url, target, files)
    note_landing(engine, url, None)
    mark_merged(engine.store, repo, engine.clock())


def land_now(engine: Engine, url: str) -> None:
    if done := next((r for r in engine.store.all() if r.pr == url and r.stands == "finished" and not r.landed), None):
        engine.land(done)  # at once, rather than at the next tick


CANCEL_SAID = "it waits for a new go from you, as you cancelled its merge"


def landing_on(cfg: dict[str, Any]) -> bool:
    return {"land", "merge"} <= acts_of(cfg)


def saved_landing(store: Store, cfg: dict[str, Any], read: Callable[[str], dict[str, Any]] | None = None) -> Landing:
    """What the board sorts finished drafts by, from the files alone. `read` takes the place of a read that counts a broken file as empty."""
    repos = {name for name in cfg.get("repos", {}) if landing_on(cfg) and allowed(cfg, name, "merge")}

    @cache
    def latest() -> dict[tuple[str, str, str], dict[str, Any]]:
        return {(e["type"], e["repo"], e["key"]): e for e in store.history() if e["type"] in ("sized", "rated", "profiled")}

    def allows(run: Run) -> bool:
        ticked = landing.verdicts.get("cells", {}).get(run.pr)  # rated from the labels as the last tick read them
        return run.repo in repos and (saved_cell(latest(), run) if ticked is None else ticked) in allowed(cfg, run.repo, "merge")

    landing = Landing(*((read or partial(read_state, store))(file) for file in (MERGING, DROPPED, CANCELLED, LANDING, LANDED, VERDICTS)), repos, allows)
    return landing


def saved_cell(latest: dict[tuple[str, str, str], dict[str, Any]], run: Run) -> str:
    """The cell of a run's work item as without_me.rating would give it, from the log and the run file alone. Empty where it has no size or no risk."""
    started, found = latest.get(("profiled", run.repo, run.key), {}), []
    for kind, choices, event, by in (("size", SIZES, "sized", "sized_by"), ("risk", RISKS, "rated", "rated_by")):
        chosen = latest.get((event, run.repo, f"prep-{run.key}"), {}).get(kind, "")
        labelled = started.get(kind, "") if started.get(by) in ("prepare", "label") else ""
        if not (own := {chosen, labelled} & set(choices)):  # a cell or a floor alone rates nothing, as at the merge
            return ""
        found.append(max(own | ({*run.cell.split("-"), run.risk} & set(choices)), key=choices.index))
    return "-".join(found)


def delivered(runs: list[Run], name: str, url: str) -> Run | None:
    """The finished run that delivered the PR."""
    return next((r for r in runs if r.repo == name and r.pr == url and r.stands == "finished" and not (r.landed or r.held or r.on_a_pr or r.independent or r.preparing)), None)


def offers(engine: Engine, run: Run, url: str, reviewed: str, pushed: str) -> bool:
    """Whether this run only holds the merge offer of a clean second AI review. pushed is the head the delivery pushed: past it, only a review of the commit lets the tick merge, so an older offer holds nothing."""
    return run.independent and run.offered and run.stands == "wait" and (run.read_head == reviewed or reviewed != pushed) and url in listed_prs(engine.store.files(run))


def open_decision(engine: Engine, cfg: dict[str, Any], run: Run, url: str, reviewed: str, past: str = "") -> str:
    """A gate, a stop or a question from the Principal that names the work item or the PR. A clean review's offer doesn't count, nor does the stop of the review `past`."""
    from .features import asks  # here, as features load this module

    keys = [f"{run.repo}/{run.key}", f"#{run.key}"] if run.key.isdigit() else [run.key]  # a bare number is in any count
    named = re.compile(rf"(?<![\w-])(?:{'|'.join(map(re.escape, [*keys, url, '#' + url.rsplit('/', 1)[-1]]))})(?![\w-])")
    for one in asks.listing(engine, cfg):
        if one.kind not in ("gate", "stop", "lead") or one.run and (offers(engine, one.run, url, reviewed, run.pushed) or one.kind != "lead" and (one.run.repo, one.run.key) == (run.repo, past)):
            continue
        if named.search(" ".join([one.ref, one.url, one.ask, *one.why_now, one.holds_up, *(text for _, text, _, _ in one.options)])):
            return f"an open decision names it: {one.ask}"
    return ""


def hold_stack(engine: Engine, cfg: dict[str, Any], heads: dict[str, str], reviewed: str = "") -> tuple[str, str]:
    """hold() of each layer, foot first, or of the one PR. A refusal is given only where no layer waits, as a wait is told to nobody."""
    layers, refused = list(heads), []
    for layer, head in heads.items():
        kind, why = hold(engine, cfg, layer, head, reviewed, layers)
        if kind:
            refused.append((kind, in_its_stack(layers, layer, why)))
            if kind != "refuse":
                return refused[-1]
    return refused[0] if refused else ("", "")


def in_its_stack(layers: list[str], layer: str, why: str) -> str:
    """Why a PR is held, with the layer that holds it where there are more."""
    return f"{layer} holds its stack: {why}" if len(layers) > 1 else why


def read_layers(engine: Engine, layers: Iterable[str]) -> dict[str, Layer]:
    landing, found = engine.store.read(LANDING), {}
    for layer in layers:
        pr = engine.tools.pr_state(layer, fresh=True)
        found[layer] = Layer(*engine.tools.checks(layer), pr["state"], pr["isDraft"], landing.get(layer, {}).get("ready"))
    return found


def reread(engine: Engine, heads: dict[str, str]) -> dict[str, Layer]:
    """The stack read once more. Raises StackChanged where it isn't the one at heads, or a layer left draft with no mark from the tick."""
    layers: list[str] = []
    for layer in reversed(heads):  # the top one gives them all, unless the stack was taken apart
        if layer not in layers:
            layers += engine.tools.open_stack(layer) or [layer]
    now, why = read_layers(engine, layers), "" if layers == list(heads) else "its stack changed"
    if now[top := next(reversed(heads))].state == "MERGED":  # by someone else, so there's no failed merge to tell of
        raise ToolError(f"{top} has merged meanwhile.")
    for layer, at in now.items():
        if not why and at.head != heads[layer]:
            why = in_its_stack(layers, layer, "it was pushed to since the tick read it")
        if not why and not at.draft and at.ready != at.head:
            why = in_its_stack(layers, layer, "it has left draft with no mark from the tick")
    if why:
        for layer, at in now.items():
            note_landing(engine, layer, at.head)
        raise StackChanged(f"The tick won't merge it: {why}.")
    return now


def hold_green(engine: Engine, seen: dict[str, list[dict[str, str]]], why: str) -> None:
    """Has `workshop status` say why each layer whose checks passed is held. A reason of its own from this tick stays."""
    for layer, checks in seen.items():
        if ci_state(checks) == "passed":
            engine.holds.setdefault(layer, why)


def judge(engine: Engine, layers: Iterable[str], kind: str, why: str) -> None:
    """Saves the verdict on each layer for the board, whatever its checks say. One the PR has from this tick stays."""
    from .features import second_check

    if why.endswith((second_check.YOURS, CANCEL_SAID)):  # a merge rule reads it as held: features/land.md
        kind = "leave"
    for layer in layers:
        said = re.sub(r"\S+/pull/(\d+) holds its stack", r"#\1 holds its stack", why.removeprefix(f"{layer} holds its stack: "))
        engine.verdicts.setdefault(layer, {"kind": kind, "why": said})


def unread(engine: Engine, url: str, failed: BaseException) -> tuple[str, str]:
    """The verdict on a PR where a read of it failed: features/land.md."""
    last = engine.store.read(VERDICTS).get("prs", {}).get(url, {})
    if last.get("kind") in ("leave", "refuse"):
        return last["kind"], last["why"]
    if passes(failed):
        return "wait", str(failed)
    return "leave" if last.get("why", "").startswith(UNREAD) else "wait", f"{UNREAD}{failed}"


def worked_since(engine: Engine, run: Run) -> bool:
    """Whether a reply run you haven't sent has a commit or edit in its checkout that never left."""
    if not run.replying or run.replied or not run.worktree or not (work := Path(run.worktree)).is_dir():
        return False
    try:
        return bool(engine.tools.changes(work) or engine.tools.unpushed(work, run.branch))
    except STOPS:  # not known, which must not read as none
        return True


def local_hold(engine: Engine, cfg: dict[str, Any], url: str) -> tuple[str, str]:
    """The first conditions of hold(), which call nothing."""
    if not landing_on(cfg):
        return "leave", "`[lead] act` leaves out " + " and ".join(sorted({"land", "merge"} - acts_of(cfg)))
    if cancelled := engine.store.read(CANCELLED).get(url):
        return "held", cancelled
    if not (run := delivered(engine.store.all(), repo_of(cfg, url)[0], url)):
        return "leave", "no finished run delivered it"
    if run.hold_reason:
        return "held", f"{run.key} is on hold: {run.hold_reason}"
    return "", ""


def hold(engine: Engine, cfg: dict[str, Any], url: str, head: str, reviewed: str = "", layers: list[str] | None = None) -> tuple[str, str]:
    """Every condition of a merge the tick starts, draft or not: features/land.md. Gives a kind and why, or two blanks.

    "wait" clears by itself, and so does "held", which gives up the turn of the repo. "leave" is the Principal's, and nothing is said of it. "refuse" is told as a failed merge.
    head is the commit to merge, and reviewed the one an update started from. layers is the whole stack the caller holds to this, without which a PR in one is left.
    """
    engine.tools.cool()  # a merge turns on what is true now
    name, reviewed = repo_of(cfg, url)[0], reviewed or head
    if (local := local_hold(engine, cfg, url))[0]:
        return local
    run = delivered(engine.store.all(), name, url)
    pr = engine.tools.pr_state(url, fresh=True)
    if pr.get("state", "OPEN") != "OPEN":
        return "leave", "it is no longer open"
    if (stack := engine.tools.open_stack(url)) != layers and (stack or len(layers or []) > 1):
        return "leave", "its stack changed" if layers else "it is in a stack"
    past = ""  # a stopped review that review_hold() speaks for below
    for other in engine.store.all():
        if other.pr != url:
            continue
        if other.below or other.merge_after:
            return "held", "a layer below it or an order to merge in holds it"
        unsent = other.left_unpushed or other.on_a_pr and other.with_you
        if not other.landed and (other.stands != "finished" or unsent) and not offers(engine, other, url, reviewed, run.pushed):
            why = review_hold(engine, name, url, pr_cell(engine, cfg, name, url)[1], reviewed, head, run.pushed) if other.key == run.reviewed_by else ""
            if why in (RUNNING, NO_VERDICT):
                return "wait" if why == RUNNING else "leave", why
            if other.stands == "working" or not (why == DUE or why and run.of_reply):
                return "held", f"{other.key} isn't finished with it"
            past = other.key
        if not other.landed and worked_since(engine, other):
            return "held", f"{other.key} has a commit or edit in its checkout that isn't on the PR"
    if why := open_decision(engine, cfg, run, url, reviewed, past):
        return "held", why
    why, cells = merge_check(engine, cfg, name, url)
    if why:
        return "leave", why
    if "dependabot" in engine.tools.author(url):
        return "leave", "it is from Dependabot"
    gap = engine.tools.against_base(url, head)
    files = gap.get("files")
    if files is None or gap["mergeable"] == "CONFLICTING" or any(sets_checks(path) or path.startswith(".github/") for path in files):
        return "leave", "it changes CI, conflicts or its files can't be read in full"
    if stack and gap["behind"]:  # an update would make a head no review has read
        return "leave", f"it is behind {gap['branch']}"
    if engine._release_steps(run, pr)[0]:
        return "leave", "it has release steps"
    from .features import second_check

    if checked := second_check.covers_cell(cfg, name, cells[-1]):
        if not run.check_due:  # the labels can give a risk the run didn't start with, and then nothing else would check it
            run.check_due = True
            engine.save(run)
        if why := second_check.holds(engine, run, reviewed):
            return "held", why
    if why := review_hold(engine, name, url, cells[-1], reviewed, head, run.pushed, checked):
        if why == DUE:  # a rule below can still leave the PR, and then no review starts: features/land.md
            kind, said = last_rules(engine, cfg, url, cells, stack, layers)
            if kind == "refuse":  # a failed merge marks the head as tried, which gets no review: features/land.md
                return "leave", said
            return (kind, said) if kind else ("wait", why)
        return "wait" if why == RUNNING else "leave", why
    seen, checks = engine.tools.checks(url)
    if seen != head:
        return "wait", "its head moved"
    if ci_state(checks) != "passed":
        return "wait", "its checks haven't passed"
    if stack and basewatch.catch_up(engine, name, url, head, checks, gap):  # GitHub's compare can be late to say it is behind
        return "wait", f"a merge into {gap['branch']} isn't in it yet"
    usual = cfg["repos"][name].get("base", "main")
    base, slug = basewatch.base_of(engine, url, pr["baseRefName"], usual), owner_repo(url)
    tip = engine.tools.commit_checks(slug, engine.tools.commit_sha(slug, base))
    required = set(engine.tools.required_checks(url, base))
    if ci_state(tip) != "passed" or required - {c["name"] for c in tip}:
        return "wait", f"the checks on {base} haven't all passed"
    if not pr["isDraft"] and required - {c["name"] for c in checks}:  # some start only on leaving draft
        return "wait", f"a check {base} requires hasn't started on it"
    if red := basewatch.refusal(engine, url, pr, head, usual, checks):
        return "wait", red
    return last_rules(engine, cfg, url, cells, stack, layers)


def last_rules(engine: Engine, cfg: dict[str, Any], url: str, cells: list[str], stack: list[str], layers: list[str] | None) -> tuple[str, str]:
    """The end of hold(): the rules that are read after every wait."""
    name = repo_of(cfg, url)[0]
    admin = set(cells) <= set(allowed(cfg, name, "admin"))
    why = not_ready(engine, url, admin, drafts=bool(stack)) or engine.tools.open_threads(url) and "it has an open thread"
    if why:  # after every wait, as a wait is told to nobody
        return "refuse", str(why)
    try:  # last, so it's read only for a PR that passes all else
        events = engine.tools.timeline(url)
    except STOPS as failed:  # the merge only waits: features/land.md
        for layer in layers or [url]:
            judge(engine, [layer], *unread(engine, layer, failed))
        return "wait", f"GitHub's events for it can't be read: {failed}"
    return ("leave", "it was put back to draft") if any(e.get("event") == "convert_to_draft" for e in events) else ("", "")


def review_due(engine: Engine, cfg: dict[str, Any], delivery: Run, head: str) -> bool:
    """Whether the tick waits on nothing but a review of this head, which a reply run pushed, and leaves no layer of its stack to the Principal."""
    url = delivery.pr
    tried = delivery.review_head == head or engine.store.read(LANDING).get(url, {}).get("head") == head
    if tried or head not in reply_pushes(engine.store.history(), delivery.repo, url):  # ahead of hold(), which reads GitHub
        return False
    layers = engine.tools.open_stack(url)
    if hold(engine, cfg, url, head, layers=layers) != ("wait", DUE):
        return False
    return all(hold(engine, cfg, layer, engine.tools.checks(layer)[0], layers=layers)[0] not in ("leave", "refuse") for layer in layers if layer != url)


def note_landing(engine: Engine, url: str, head: str | None, **waits: Any) -> None:
    """Records the head the tick tried, or with None forgets the PR. The marks `ready` and `sent` stay until it's forgotten."""
    found = engine.store.read(LANDING)
    was = found.pop(url, {})
    marks = {key: was[key] for key in ("ready", "sent") if key in was}
    engine.store.write(LANDING, found if head is None else found | {url: {"head": head, **marks, **waits}})


def mark_landing(engine: Engine, url: str, **marks: Any) -> None:
    """Sets a mark on the PR and leaves the head tried as it is."""
    found = engine.store.read(LANDING)
    engine.store.write(LANDING, found | {url: {"head": ""} | found.get(url, {}) | marks})


def look_again(engine: Engine, layers: Iterable[str]) -> None:
    """Has the next tick try these again. Every layer, as one still marked as tried holds its stack."""
    for layer in layers:
        note_landing(engine, layer, "")


def unsend(engine: Engine, layers: Iterable[str]) -> None:
    for layer in layers:
        mark_landing(engine, layer, sent=None)


def settle_sent(engine: Engine, cfg: dict[str, Any]) -> None:
    """Records each merge the tick sent and couldn't read back, once GitHub answers: features/land.md."""
    for url, entry in engine.store.read(LANDING).items():
        if not (sent := entry.get("sent")):
            continue
        repo = repo_of(cfg, url)[0]
        try:
            state = engine.tools.pr_state(url, fresh=True)["state"]
        except STOPS as failed:  # the next tick asks again
            engine.store.note(repo, key_of(engine, url), "check_failed", reason=f"reading whether {url} merged: {failed}")
            continue
        if state == "MERGED":
            record_merge(engine, repo, url, **sent)
            landed_by_tick(engine, repo, url)
            land_now(engine, url)
        else:
            mark_landing(engine, url, sent=None)


def landed_by_tick(engine: Engine, repo: str, url: str) -> None:
    key = next((r.key for r in engine.store.all() if r.repo == repo and r.pr == url and not (r.on_a_pr or r.independent)), key_of(engine, url))
    engine.store.note(repo, key, "landed_by_tick", pr=url)
    note_landing(engine, url, None)


def tick_merge(engine: Engine, cfg: dict[str, Any], url: str, heads: dict[str, str], reviewed: str = "") -> str:
    """merge(), for a merge the tick starts. heads has each layer that lands, with this PR on top."""
    said = merge(engine, cfg, url, heads[url], tick=heads, reviewed=reviewed)
    if url not in engine.store.read(MERGING):  # nothing waits, so the head is not held as tried
        if isinstance(said, Updating):
            look_again(engine, heads)
        else:
            note_landing(engine, url, None)
    return said


def moved_on(engine: Engine, repo: str, url: str, head: str) -> str:
    """What another command did while the lock was let go: said, where the merge needs no more, or raised where it can't go on. Nothing where it can."""
    if engine.store.read(MERGING).get(url):
        return Updating(f"{url} is waiting for its checks on another go. It merges once they pass.")
    state = engine.tools.pr_state(url)["state"]
    if state == "MERGED":
        return f"{url} was merged meanwhile."
    if state != "OPEN":
        raise ToolError(f"{url} was closed while it waited, so it isn't merged.")
    if (now := engine.tools.checks(url)[0]) != head:
        raise head_moved(engine, repo, url, head, now)
    return ""


def names(sha: str, head: str) -> bool:
    return sha == head or len(sha) >= 7 and head.startswith(sha)


def ready_checks(engine: Engine, repo: str, url: str, head: str, before: list[dict[str, str]]) -> list[dict[str, str]]:
    """The PR's checks once leaving draft starts one, or none where nothing shows within CI_SETTLE.

    One has started where a name is new, or a check is running or failed again. An unrequired one that was already running counts too, which only makes the merge wait.
    """
    known = {c["name"] for c in before}
    for _ in range(CI_SETTLE // READY_POLL):  # counted, not timed, so it ends whatever the clock says
        engine.wait(READY_POLL)
        now, checks = engine.tools.checks(url)
        if now != head:
            raise head_moved(engine, repo, url, head, now)
        if ci_state(checks) in ("failed", "pending") or {c["name"] for c in checks} - known:
            return checks
    return []


def required_by(engine: Engine, repo: str, url: str, branch: str) -> set[str] | None:
    """The checks the branch requires, or None where they can't be read. A fault that passes raises Offline, so a saved merge is tried again."""
    try:
        return set(engine.tools.required_checks(url, branch))
    except STOPS as failed:
        if passes(failed):
            raise Offline(str(failed)) from failed
        engine.store.note(repo, key_of(engine, url), "check_failed", reason=f"reading the checks {branch} requires for {url}: {failed}")
        return None


def proving(engine: Engine, cfg: dict[str, Any], repo: str, url: str, branch: str, pending: dict[str, Any] | None) -> str:
    """The branch whose required checks a merge needs: the PR's own base, or the foot of its stack where `touched` leaves the full suite to CI or no person gave the go."""
    table = cfg["repos"][repo]
    return basewatch.base_of(engine, url, branch, table.get("base", "main")) if table.get("commands", {}).get("touched") or alone(engine, pending) else branch


def unproven_by(checks: list[dict[str, str]], required: set[str]) -> list[str]:
    """The required checks that are missing, or have a run that didn't pass."""
    return sorted(name for name in required if {c["state"] for c in checks if c["name"] == name} != {"SUCCESS"})


def waited_for(checks: list[dict[str, str]], required: set[str] | None) -> list[dict[str, str]]:
    """The checks whose end a merge waits for: the required ones, or all of them where none is required or known. A failed check is the caller's to refuse."""
    return [c for c in checks if c["name"] in required] if required else checks


def carries(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any], head: str) -> bool:
    """Whether head is the commit you approved with a commit of the base merged in and nothing else. Your go covers that.

    Every merge of the base, GitHub's for workshop too, has its files checked against a clean merge in a local clone, as anyone with push access can give a commit those parents.
    """
    if head == pending.get("fixed"):  # workshop's own conflict fix, which passed its checks
        return True
    parents = engine.tools.parents(url, head)
    if len(parents) != 2 or parents[0] != pending["from"]:
        return False
    work = Path(cfg["repos"][repo_of(cfg, url)[0]]["path"]).expanduser()
    return engine.tools.took_base(work, url, pending["from"], parents[1], head, pending["branch"])


def waits_out(engine: Engine, pending: dict[str, Any], failed: Exception) -> bool:
    """Whether a saved merge is kept over this failure: GitHub out of reach, or files that can't be compared for less than CI_MINUTES."""
    return isinstance(failed, Offline) or isinstance(failed, tools.Uncompared) and engine.clock() - pending["since"] < CI_MINUTES * 60


def settled(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any], checks: list[dict[str, str]], branch: str) -> bool:
    """Whether the update's checks are all in, for the base the PR has now, which is branch. Right after a push the list is empty or partial, so each check the approved commit had is waited for.

    One that hasn't started once CI_SETTLE has passed isn't, as long as at least one other of them is back, unless the base requires it.
    Some only run when a PR is marked ready or labelled, so never come back. One that has started holds the merge until it finishes, unless the base requires others and not it.
    The base's required checks count whether or not they've started.
    An update also waits on a merge made before it whose commit isn't read, as another update would bring nothing.
    """
    if pending["rounds"] and basewatch.unread_before(engine, url, pending["branch"], pending["since"]):
        return False
    waited = engine.clock() - pending["since"]
    before, present = set(pending["checks"]), {c["name"] for c in checks}
    if waited < CI_SETTLE or before and not before & present:
        return False
    repo = repo_of(cfg, url)[0]
    required = required_by(engine, repo, url, proving(engine, cfg, repo, url, branch, pending))
    if unfinished(waited_for(checks, required)):
        return False
    if required is None:  # every earlier check is, so it never merges on less
        if not checks:
            return bool(pending.get("ready") and pending.get("drafted"))  # merge() then refuses your go, as nothing is left to wait for
        required = before
    return required <= present


def update(engine: Engine, repo: str, url: str, head: str, checks: list[dict[str, str]], gap: dict[str, Any], pending: dict[str, Any] | None, run: str, cfg: dict[str, Any] | None = None) -> Updating:
    """Merges the base into the PR's branch on GitHub, never rebasing, and leaves the merge for later. Given cfg with `fix` and `merge` in `[lead] act`, a conflict starts workshop's fix where the repo's `without_me` allows the merge."""
    branch = gap["branch"]

    def fixes() -> bool:
        return cfg is not None and {"fix", "merge"} <= acts_of(cfg) and not merge_refusal(engine, cfg, repo, url)

    conflict = f"{url} conflicts with {branch}: run workshop fix-conflict {url}; where watch is on, the next tick starts it itself."
    if gap["mergeable"] == "CONFLICTING":
        if fixes():
            return fix_first(engine, cfg, url, head, checks, gap, pending, run)
        raise ToolError(conflict)
    rounds = pending["rounds"] if pending else 0
    if rounds >= MERGE_ROUNDS:
        raise ToolError(f"{branch} keeps moving: {url} is behind it again after {rounds} updates. Merge it again once {branch} is quieter.")
    try:
        engine.tools.update_branch(url, head)
    except tools.HeadMoved as refusal:
        log_refusal(engine, repo, refusal)
        raise
    except tools.MergeConflict:
        if fixes():
            return fix_first(engine, cfg, url, head, checks, gap, pending, run)
        raise ToolError(conflict) from None
    except ToolError as refused:
        if gap["behind"] or "no new commits on the base branch" not in str(refused) or not basewatch.unread_before(engine, url, branch, engine.clock()):
            raise
    made = engine.store.read(UPDATES)
    engine.store.write(UPDATES, made | {url: [*made.get(url, []), [head, gap["base"]]]})
    approved = pending["approved"] if pending else head
    found = pending["checks"] if pending else [c["name"] for c in checks]
    wait_for(engine, url, {"approved": approved, "from": head, "base": gap["base"], "branch": branch, "checks": found, "since": engine.clock(), "rounds": rounds + 1, "run": run} | go_of(engine, pending) | ({"fixed": pending["fixed"]} if pending and pending.get("fixed") else {}) | ({} if gap["behind"] else {"level": True}))
    engine.store.note(repo, key_of(engine, url), "merge_updated", pr=url, approved=approved, base=gap["base"])
    did = f"Brought #{url.rsplit('/', 1)[-1]} up to date with {branch}" if gap["behind"] else f"#{url.rsplit('/', 1)[-1]} has nothing to bring from {branch}"
    return Updating(f"{did}. It merges once its checks pass.")


def fix_first(engine: Engine, cfg: dict[str, Any], url: str, head: str, checks: list[dict[str, str]], gap: dict[str, Any], pending: dict[str, Any] | None, run: str) -> Updating:
    """With `fix` and `merge` in `[lead] act`, a conflict starts workshop's own fix, and your go waits for it."""
    name, number = repo_of(cfg, url)
    key = f"conflict-{number}"
    before, cancelled = engine.store.read(MERGING).get(url), engine.store.read(CANCELLED)
    wait_for(engine, url, {"approved": pending["approved"] if pending else head, "from": head, "base": gap["base"], "branch": gap["branch"], "checks": pending["checks"] if pending else [c["name"] for c in checks], "since": engine.clock(), "rounds": pending["rounds"] if pending else 0, "run": run, "fixing": key, "fixed": ""} | go_of(engine, pending))
    if not (engine.store.exists(name, key) and (fixer := engine.store.load(name, key)).stands != "finished" and not fixer.landed):
        try:
            begin_fix_conflict(engine, cfg, url)  # its checkout ends the go written above where it holds a commit you didn't see
        except BaseException:
            if before:
                wait_for(engine, url, before)
            else:
                drop(engine, url)
            if url in cancelled:
                engine.store.write(CANCELLED, engine.store.read(CANCELLED) | {url: cancelled[url]})
            raise
    if url not in engine.store.read(MERGING):
        return Updating(f"#{number} conflicts with {gap['branch']}, so {key} fixes it. Your go ended, as {key} started from a commit you didn't see.")
    return Updating(f"#{number} conflicts with {gap['branch']}, so {key} fixes it first. It merges once the fix passes its checks.")


def go_of(engine: Engine, pending: dict[str, Any] | None) -> dict[str, Any]:
    """Marks a saved merge no person gave a go for, so the tick holds it to what the repo allows again before it merges. The target of a go stays too."""
    return ({"lead": True} if alone(engine, pending) else {}) | {mark: pending[mark] for mark in ("drafted", "target") if (pending or {}).get(mark)}


def target_of(engine: Engine, url: str, branch: str, usual: str) -> dict[str, Any]:
    """What a go is for: the base of the PR, the branch it lands on, and the PRs below that land with it. One closed unmerged counts, as its commits land too."""
    onto = basewatch.base_of(engine, url, branch, usual)
    return {"base": branch, "onto": onto, "below": list(takewhile(lambda layer: layer != url, engine.tools.open_stack(url))) if onto != branch else []}


def off_target(pending: dict[str, Any], now: dict[str, Any]) -> str:
    """Why your go ended, where the PR now has a target you didn't give it for: docs/how-to/deploy.md. A lower PR that merges takes nothing from a go. An entry with no target is compared by its base alone."""
    changed = "Your go ended, as someone changed the base of the PR from {} to {}."
    if not (was := pending.get("target")):
        return "" if now["base"] == pending["branch"] else changed.format(pending["branch"], now["base"])
    if now["onto"] != was["onto"]:
        return f"Your go ended, as it was for a merge into {was['onto']} and the PR now goes into {now['onto']}."
    if new := [f"#{layer.rsplit('/', 1)[-1]}" for layer in now["below"] if layer not in was["below"]]:
        return f"Your go ended, as {', '.join(new)} would now merge with it."
    return "" if now["base"] in (was["base"], was["onto"]) else changed.format(was["base"], now["base"])


def take_over(engine: Engine, url: str, pending: dict[str, Any], head: str, target: dict[str, Any]) -> dict[str, Any]:
    """Makes a saved merge yours, for the target its PR has as you give your go."""
    taken = pending | {"target": target}
    if pending.get("lead"):
        taken["lead"] = False
    if pending.get("ready") and head == pending["from"]:  # an update made before is still compared with the base it brought in
        taken["branch"] = target["base"]
    if taken != pending:
        wait_for(engine, url, taken)
    return taken


def wait_for(engine: Engine, url: str, entry: dict[str, Any]) -> None:
    if not entry.get("lead") and url in (cancelled := engine.store.read(CANCELLED)):  # only here, as a refused go lifts nothing
        engine.store.write(CANCELLED, {other: why for other, why in cancelled.items() if other != url})
    engine.store.write(MERGING, engine.store.read(MERGING) | {url: entry})


def forget_drop(engine: Engine, url: str) -> None:
    """Takes the notice of a dropped go off needs-you."""
    if url in (notices := engine.store.read(DROPPED)):
        engine.store.write(DROPPED, {other: notice for other, notice in notices.items() if other != url})


def cancel(engine: Engine, cfg: dict[str, Any], url: str) -> str:
    """Ends a waiting merge at your word, that of its whole stack too. The run that listed the PR is answered, and no notice is left, as you asked."""
    url, why = url.rstrip("/"), "you cancelled the merge"
    if not (entry := end_go(engine.store, saved_under(engine, url), why)):
        raise ToolError(f"{url} has no merge waiting.")
    forget_drop(engine, url)
    engine.store.write(CANCELLED, engine.store.read(CANCELLED) | {url: CANCEL_SAID})
    engine.store.note(repo_of(cfg, url)[0], key_of(engine, url), "merge_held", pr=url, why=why)
    if entry["run"]:
        tell_run(engine, cfg, url, entry["run"], why)
    return f"Cancelled the merge of {url}."


def drop(engine: Engine, url: str) -> None:
    engine.store.write(MERGING, {other: entry for other, entry in engine.store.read(MERGING).items() if other != url})


def merge_listed(engine: Engine, cfg: dict[str, Any], run: Run, ready: str = "", old_go: bool = False) -> str:
    """The PRs a run listed, approved and merged on your go. The agent never does it, so auto mode has nothing to refuse.

    Each merges only at the head recorded when you were asked. One that has moved, or has none, is asked about again, once. A second AI review's offer isn't: a moved head ends it.
    One being brought up to date is waited for, and the agent is answered once none is. ready is the one whose checks the tick has seen pass.
    old_go says no command gave this, as an earlier go is carried on. That finishes the merge of ready and starts none. Without it, this is a new go for each PR listed, for the target each has before any merges.
    """
    folder = engine.store.files(run)
    if not (urls := listed_prs(folder)):
        raise ToolError(f"{run.key} lists no PRs to merge.")
    heads = merge_heads(folder)
    done, failed = list(heads.get("done", [])), list(heads.get("failed", []))  # from before it asked again
    stopped: dict[str, str] = dict(heads.get("held", {}))  # why each one isn't merged, kept while others are waited for
    moved: dict[str, tuple[str, str]] = {url: (head, why) for url, (head, why) in heads.get("moved", {}).items()}  # each one's head now, and why it wasn't merged, kept too
    aims: dict[str, dict[str, Any] | Exception] = {}  # the target of your go for each, or why it can't be read
    waiting: list[str] = []
    unread: list[str] = []
    old_go = old_go or bool(ready)
    if not old_go:
        engine._log_answer(run, "approved")
        try:
            end_ticks(engine, {url: heads.get(url, "") for url in urls})
        except Offline:
            raise
        except STOPS:  # the loop meets it again, and the run is answered
            pass
        if engine.person and (stopped or moved):  # why your earlier go ended says nothing of this one, which is taken by now
            stopped, moved = {}, {}
            heads = {key: value for key, value in heads.items() if key not in ("held", "moved")}
            (folder / MERGE_HEADS).write_text(json.dumps(heads, indent=2), encoding="utf-8")
        for url in urls:
            try:
                if (pr := engine.tools.pr_state(url))["state"] != "MERGED":
                    aims[url] = target_of(engine, url, pr["baseRefName"], cfg["repos"][repo_of(cfg, url)[0]].get("base", "main"))
            except STOPS as failure:  # raised at its turn, as a go with no target could land anywhere
                aims[url] = failure

    def aim() -> dict[str, Any] | None:
        """The target of the go for this url: read above, or saved with the merge that is carried on."""
        if isinstance(found := aims.get(url) or (pending or {}).get("target"), Exception):
            raise found
        return found

    for url in urls:
        pending = engine.store.read(MERGING).get(url)
        if pending and pending.get("tick"):  # the tick's own, which this go neither waits on nor ends
            pending = None
        if pending and url != ready and url not in stopped and url not in moved and not pending["run"]:  # started by M. First, as the run must hear how it ends also where a read fails
            pending = pending | {"run": f"{run.repo}/{run.key}"}
            engine.store.write(MERGING, engine.store.read(MERGING) | {url: pending})
        try:
            if (pr := engine.tools.pr_state(url))["state"] != "MERGED":
                if url in stopped:
                    continue
                if url in moved:  # refused already, so you're asked about the head it has by then
                    with suppress(*STOPS):
                        moved[url] = engine.tools.checks(url)[0], moved[url][1]
                    continue
                if pending and url != ready:
                    if engine.person and not old_go:  # a new go, which counts where it is for the commit that waits
                        approved, head = heads.get(url, ""), engine.tools.checks(url)[0]
                        if approved in (pending["approved"], head):
                            take_over(engine, url, pending, head, aim())
                    waiting.append(url)
                    continue
                if old_go and url != ready:
                    raise ToolError("your go for it ended before it merged. Give a new one.")
                approved, head = heads.get(url, ""), engine.tools.checks(url)[0]
                if not approved:
                    moved[url] = head, "no commit was recorded when you were asked"
                    if pending:
                        drop(engine, url)
                    continue
                # An approval goes on whatever is there, so a push already made stops before yours does.
                # An update is compared before the approval too, and carries only the commit its own go approved.
                carried = bool(pending) and (head != approved or head != pending["from"]) and carries(engine, cfg, url, pending, head)
                if head != approved and not (carried and names(approved, pending["approved"])):
                    raise head_moved(engine, repo_of(cfg, url)[0], url, approved, head)
                target = aim()
                engine.tools.look_alikes(*read_by_name(engine, cfg, url, pr))
                if not alone(engine, pending):  # an approval is in your name
                    engine.tools.approve(url, f"{engine.mark}Approved for {run.key} on your go in workshop.")
                said = merge(engine, cfg, url, approved, f"{run.repo}/{run.key}", bound=target)
                stopped = dict(merge_heads(folder).get("held", {})) | stopped  # a conflict fix that merge starts can end a go listed here, so it is read again
                if isinstance(said, Updating):
                    waiting.append(url)
                    continue
                if pending and pending.get("fixed"):
                    engine.store.note(run.repo, run.key, "lead_acted", act="merge", pr=url)
            done.append(url)
            moved.pop(url, None)
        except tools.HeadMoved as refusal:
            moved[url] = refusal.head, str(refusal)
            if pending and (run.independent or heads.get("reasked")):  # nothing asks you again
                leave_notice(engine, url, str(refusal), f"{run.repo}/{run.key}")
        except STOPS as failure:
            if pending and (url != ready or waits_out(engine, pending, failure)):  # it's still waiting, and the next tick tries again
                if isinstance(failure, tools.Uncompared):
                    engine.store.note(run.repo, run.key, "check_failed", reason=f"finishing the merge of {url}: {failure}")
                if url != ready and engine.person and not old_go:
                    unread.append(f"{url} keeps the go it had. Where its base has changed, give yours again: {failure}")
                waiting.append(url)
                continue
            stopped[url] = " ".join(str(failure).split())
            if pending and pending.get("drafted"):
                stopped[url] += back_to_draft(engine, url)
            if pending:
                leave_notice(engine, url, stopped[url], f"{run.repo}/{run.key}")
        if pending:
            drop(engine, url)
    done = list(dict.fromkeys(done))
    if waiting:
        (folder / MERGE_HEADS).write_text(json.dumps(heads | {"held": stopped, "moved": moved}, indent=2), encoding="utf-8")
        return "\n".join([f"Approved and merged: {', '.join(done) or 'none'}.", f"Waiting on checks: {', '.join(waiting)}. {run.key}'s agent is answered once they're done.", *unread])
    failed += [f"{url}: {why}" for url, why in stopped.items()]
    if moved and not heads.get("reasked") and not run.independent:  # a second AI review's offer is for the commit it read, so a moved head ends it
        (folder / MERGES).write_text("".join(f"{url}\n" for url in moved), encoding="utf-8")
        record = {url: head for url, (head, _) in moved.items()} | {"reasked": True, "done": done, "failed": failed}
        (folder / MERGE_HEADS).write_text(json.dumps(record, indent=2), encoding="utf-8")
        brief = asked_again(run, {url: head for url, (head, _) in moved.items()}, heads, done, failed)
        engine.ask_again(run, brief, "question")
        return brief
    failed += [f"{url}: {why}" for url, (_, why) in moved.items()]
    (folder / MERGES).unlink(missing_ok=True)  # a tick that saw the merge first has closed the offer
    (folder / MERGE_HEADS).unlink(missing_ok=True)
    text = "\n".join([f"Approved and merged: {', '.join(done) or 'none'}.", *([f"Not merged: {'; '.join(failed)}"] if failed else [])])
    engine.answer(run, text, who="Workshop, on the person's go,", where="with merge-listed")
    return text


def asked_again(run: Run, moved: dict[str, str], heads: dict[str, Any], done: list[str], failed: list[str]) -> str:
    """A whole brief, or the card would fall back on the step's report, which asks about the old commits."""
    number = {url: f"#{url.rsplit('/', 1)[-1]}" for url in moved}
    changed = [f"{number[url]} {'changed since you approved it' if heads.get(url) else 'had no commit recorded'}, now at {head[:7]}." for url, head in moved.items()]
    merged = f"Merged: {', '.join(done) or 'none'}."
    others = [f"Also not merged: {'; '.join(failed)}."] if failed else []
    asks = " and ".join(f"{number[url]} at {head[:7]}" for url, head in moved.items())
    return "\n".join([
        f"Ask: Approve and merge {asks}?",
        "Why now: Your go merges only the commit you were shown.",
        f"Why now: {' '.join([merged, *changed, *others])}",
        f"Option 1: Approve and merge {asks}.",
        "Option 2: Leave them unmerged, and say what to change.",
        "Recommendation: 1, after you look at what is there now.",
    ])


def forget_updates(engine: Engine) -> None:
    """Drops what was recorded of a PR that has merged or closed: its updates, and the notice of a go that ended. One PR is asked about a tick, and each no more than hourly."""
    made, noticed = engine.store.read(UPDATES), engine.store.read(DROPPED)
    urls = [*made, *(url for url in noticed if url not in made)]
    checked = {url: at for url, at in engine.store.read(UPDATES_CHECKED).items() if url in urls}
    due = [url for url in urls if engine.clock() - checked.get(url, float("-inf")) >= UPDATES_POLL]
    if not due:
        return
    url = min(due, key=lambda one: checked.get(one, float("-inf")))
    checked[url] = engine.clock()  # a read that fails waits its turn too, so it never holds up the others
    try:
        if engine.tools.pr_state(url)["state"] != "OPEN":
            engine.store.write(UPDATES, {other: heads for other, heads in engine.store.read(UPDATES).items() if other != url})
            forget_drop(engine, url)
            del checked[url]
    except STOPS as failed:
        print(f"updates: reading whether {url} is still open: {failed}")
    engine.store.write(UPDATES_CHECKED, checked)


def finish_merges(engine: Engine, cfg: dict[str, Any]) -> None:
    """Moves on each merge that waits for checks. You're told of any that ends unmerged, and the run behind a go that ended gets its answer."""
    for url, notice in list(engine.store.read(DROPPED).items()):
        if not notice["told"]:
            engine.store.write(DROPPED, engine.store.read(DROPPED) | {url: notice | {"told": True}})  # first, so a failed answer isn't sent every tick
            tell_run(engine, cfg, url, notice["run"], notice["why"])
    settle_sent(engine, cfg)
    basewatch.look(engine)
    for url in list(engine.store.read(MERGING)):
        finish_saved(engine, cfg, url)


def finish_saved(engine: Engine, cfg: dict[str, Any], url: str, since: str = "") -> None:
    """Moves on one saved merge. Given since, only the one saved at that time, so a later go is left alone."""
    if not (pending := engine.store.read(MERGING).get(url)) or since and str(pending["since"]) != since:
        return
    try:
        finish_merge(engine, cfg, url, pending)
    except STOPS as failed:
        if waits_out(engine, pending, failed):  # the next tick tries again
            engine.store.note(repo_of(cfg, url)[0], key_of(engine, url), "check_failed", reason=f"finishing the merge of {url}: {failed}")
            return
        if isinstance(failed, tools.HeadMoved):  # a push leaves it ready: docs/how-to/deploy.md
            pending = pending | {"drafted": False}
        give_up(engine, cfg, url, pending, " ".join(str(failed).split()))


def finish_merge(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any]) -> None:
    waited, stack = engine.clock() - pending["since"], pending.get("stack", {})
    reviewed = "" if stack else pending.get("fixed") or pending["approved"]  # each layer of a stack is held to its own head
    try:
        pr = engine.tools.pr_state(url)
        state = pr["state"]
        ours = pending.get("tick") and state == "OPEN" and not pr["isDraft"]
        now = reread(engine, stack) if stack and ours else {}
        head, checks = now[url][:2] if now else engine.tools.checks(url)
        seen = {layer: at.checks for layer, at in now.items()} or {url: checks}
        usual = cfg["repos"][repo_of(cfg, url)[0]].get("base", "main")
        branch = pr.get("baseRefName") or pending["branch"]
        elsewhere = "" if pending.get("tick") or state != "OPEN" else off_target(pending, target_of(engine, url, branch, usual))
        updated = not stack and head != pending["from"] and carries(engine, cfg, url, pending, head)
        still = pending.get("ready") or pending.get("level") and waited >= CI_SETTLE
        weigh = updated or still  # an update on its way may bring the red commit
        done = weigh and all(settled(engine, cfg, layer, pending, found, branch) for layer, found in seen.items())
        every = [c if layer == url else c | {"name": f"{c['name']} on {layer}"} for layer, found in seen.items() for c in found]
        if done and unfinished(every) and basewatch.refusal(engine, url, pr, head, usual, checks):
            done = False  # over a red base, a check still going may be the one that lifts it
        red = basewatch.refusal(engine, url, pr, head, usual, checks if done else None) if weigh else ""
        kind, why = hold_stack(engine, cfg, stack or {url: head}, reviewed) if ours else ("", "")
        named = [read_by_name(engine, cfg, layer, pr if layer == url else engine.tools.pr_state(layer)) for layer in seen] if state == "OPEN" else []  # its GitHub reads wait out a fault as these do
    except StackChanged:  # told at once, as no later read mends it
        raise
    except STOPS as failed:
        if waited >= CI_MINUTES * 60:
            raise
        engine.store.note(repo_of(cfg, url)[0], key_of(engine, url), "check_failed", reason=f"finishing the merge of {url}: {failed}")
        return
    for used in named:  # outside the try above, as a name found there must end the go at once
        engine.tools.look_alikes(*used)
    listed, tick = pending["run"], pending.get("tick")
    name = repo_of(cfg, url)[0]
    if ours:
        if went_back(engine, pr, url, listed, "") or head != pending["from"] and not updated:  # a new head gets a new try
            drop(engine, url)
            look_again(engine, seen)
            return
        if updated and engine.store.read(LANDING).get(url, {}).get("ready") == pending["from"]:
            mark_landing(engine, url, ready=head, head=head)  # the tick pushed this one
        if kind in ("leave", "refuse"):
            give_up(engine, cfg, url, pending, f"The tick won't merge it: {why}.")
            return
        if kind:
            judge(engine, seen, kind, why)
        if stack and kind:
            hold_green(engine, seen, why)
        if kind == "held" and head == pending["approved"]:  # tried again once clear, and the next PR may go meanwhile
            drop(engine, url)
            look_again(engine, seen)
            return
    if listed and engine.store.find(listed).landed:  # dropped or over, so its go is too
        drop(engine, url)
    elif state == "CLOSED" and not tick:
        engine.store.write(UPDATES_CHECKED, engine.store.read(UPDATES_CHECKED) | {url: engine.clock()})  # or forget_updates takes the notice off at once
        give_up(engine, cfg, url, pending | {"drafted": False}, "Your go ended, as someone closed the PR.")
    elif state != "OPEN":
        drop(engine, url)
        if listed:
            tell_run(engine, cfg, url, listed)
    elif elsewhere:
        give_up(engine, cfg, url, pending, elsewhere)
    elif pending.get("fixing") and "merge" not in acts_of(cfg):
        give_up(engine, cfg, url, pending, "Your go ended, as `[lead] act` leaves out merge.")
    elif pending.get("fixing") and (held := merge_refusal(engine, cfg, repo_of(cfg, url)[0], url)):
        give_up(engine, cfg, url, pending, f"Your go ended, as the conflict fix is code you haven't seen: {held}.")
    elif back := went_back(engine, pr, url, listed, pending.get("fixing", "")):
        give_up(engine, cfg, url, pending, back.replace("Your go ended", "The tick left it") if tick else back)
    elif pending.get("fixing") and not pending["fixed"]:
        fixer = engine.store.load(repo_of(cfg, url)[0], pending["fixing"])
        if fixer.landed or fixer.stands == "finished":
            give_up(engine, cfg, url, pending, f"{fixer.key} ended with no fix that passed its checks.")
        elif head not in (pending["from"], fixer.pushed) and not updated:
            pushed_over(engine, cfg, url, pending, head)
    elif head == pending["from"] and not (pending.get("ready") or pending.get("level")):
        if waited >= CI_SETTLE:
            give_up(engine, cfg, url, pending, f"GitHub didn't bring its branch up to date with {pending['branch']}.")
    elif head != pending["from"] and not updated:
        pushed_over(engine, cfg, url, pending, head)
    elif red:
        if tick:  # it waits out a red base
            engine.holds[url] = red
            judge(engine, seen, "wait", red)
        else:
            give_up(engine, cfg, url, pending, red)
    elif ci_state(every) == "failed":
        red = ", ".join(c["name"] for c in every if c["state"] in FAILED_CHECKS)
        when = "after workshop's conflict fix" if pending.get("fixed") else "after it was marked ready" if pending.get("ready") else f"once it was up to date with {pending['branch']}"
        give_up(engine, cfg, url, pending, f"Checks failed {when}: {red}.")
    elif waited >= CI_MINUTES * 60 and (not done or kind and unfinished(every)):
        since = "marked ready" if pending.get("ready") else "brought up to date"
        give_up(engine, cfg, url, pending, f"Its checks hadn't finished {CI_MINUTES} minutes after it was {since}.")
    elif not done:
        return
    elif listed:
        tell_run(engine, cfg, url, listed)
    elif tick:
        if kind:
            engine.holds[url] = why
            return  # before merge() updates the branch or gives up on a red base
        try:
            tick_merge(engine, cfg, url, stack or {url: head}, reviewed)
        except STOPS as failed:
            if engine.store.read(LANDING).get(url, {}).get("sent"):  # unknown whether it merged, so settle_sent asks again
                return
            if isinstance(failed, (Offline, StackChanged, tools.Shadowed)) or hold_stack(engine, cfg, stack or {url: head}, reviewed)[0] not in ("wait", "held"):
                raise
    elif not isinstance(merge(engine, cfg, url, head), Updating) and pending.get("fixed"):
        engine.store.note(repo_of(cfg, url)[0], key_of(engine, url), "lead_acted", act="merge", pr=url)


def pushed_over(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any], head: str) -> None:
    engine.tools.notify(f"Workshop: #{url.rsplit('/', 1)[-1]} wasn't merged", f"Someone pushed to it while it waited for its checks: {url}")
    if pending["run"]:
        tell_run(engine, cfg, url, pending["run"])  # which refuses the new head, drops the entry and asks again, or says why it can't
    else:
        drop(engine, url)
        refusal = tools.HeadMoved(url, pending["approved"], head)
        log_refusal(engine, repo_of(cfg, url)[0], refusal)
        leave_notice(engine, url, f"Someone pushed to it while it waited for its checks. {refusal}")


def went_back(engine: Engine, pr: dict[str, Any], url: str, listed: str, fixing: str) -> str:
    """Why your go ended, where the PR is a draft again or a run of its own is working on it. The run that listed it never stops it, nor the conflict fix the go waits for."""
    if pr["isDraft"]:
        return "Your go ended, as the PR is a draft again."
    if worker := next((r for r in engine.store.all() if r.pr == url and r.stands == "working" and not r.reviewing and r.key != fixing and listed not in (r.key, f"{r.repo}/{r.key}")), None):
        return f"Your go ended, as {worker.key} is working on the PR."
    return ""


def leave_notice(engine: Engine, url: str, why: str, run: str = "") -> None:
    """Has needs-you and the board say why your go ended, to a run that has its answer already."""
    engine.store.write(DROPPED, engine.store.read(DROPPED) | {url: {"why": why, "run": run, "told": True}})


def give_up(engine: Engine, cfg: dict[str, Any], url: str, pending: dict[str, Any], why: str) -> None:
    """Ends a saved merge and tells you. One of the tick has each layer marked as tried by now, so no failed read here can lose that: features/land.md."""
    drop(engine, url)
    if pending.get("drafted"):
        why += back_to_draft(engine, url)
    leave_notice(engine, url, why, pending["run"])
    engine.verdicts.update({layer: {"kind": "leave", "why": why} for layer in pending.get("stack") or [url]})
    engine.store.note(repo_of(cfg, url)[0], key_of(engine, url), "merge_held", pr=url, why=why)
    engine.tools.notify(f"Workshop: #{url.rsplit('/', 1)[-1]} wasn't merged", f"{why} {url}")
    if pending["run"]:
        tell_run(engine, cfg, url, pending["run"], why)


def tell_run(engine: Engine, cfg: dict[str, Any], url: str, ref: str, why: str = "") -> None:
    """Carries on the run's merge-listed, with this PR ready to merge, or with why it won't be."""
    try:
        run = engine.store.find(ref)
        folder = engine.store.files(run)
        if url not in listed_prs(folder):
            raise ToolError(f"{ref} no longer lists {url}.")
        if why:
            heads = merge_heads(folder)
            (folder / MERGE_HEADS).write_text(json.dumps(heads | {"held": heads.get("held", {}) | {url: why}}, indent=2), encoding="utf-8")
        print(merge_listed(engine, cfg, run, "" if why else url, old_go=True))
    except STOPS as failed:
        drop(engine, url)  # or every tick would try again
        engine.tools.notify(f"Workshop: {ref} needs you", f"Its listed merges couldn't be finished: {failed}")
