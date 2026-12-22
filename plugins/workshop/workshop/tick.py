"""One tick: move every run on, look after watched PRs and merged work, and start what's ready while there's room."""

import functools
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import digest, followups, lead, outcomes, reconcile, workstream_lead
from .backlog import poll
from .boardview import DONE_HOURS, Standing
from .chat import CHAT
from .checkouts import sync_checkouts
from .engine import APPROVALS, ENVIRONMENTS, MANUAL, STOPS, SWEEP_EVERY, SWEEPS, WATCH, Engine, Park
from .keep import WATCH_DAYS, Facts, cleared, comment_ids, decide, fresh, thread_of, waiting
from .launch import PATIENCE, TICK_WAIT, BadFloor, LockLost, acts_of, begin, begin_fix_ci, begin_fix_conflict, begin_independent, begin_reply, begin_sweep, being_prepared, chat_of, floor_of, forget_unrated, locked, no_room, open_prs_held, overlap_held, prepare_source, queue_held, rate, read_limits, repo_of, running, save_skipped, set_room, stack_on, still_waits, ticket_pipeline, work_of
from .merging import finish_merges, forget_updates
from .pipeline import PipelineError
from .rating import ReadsPaused, Unrated
from .remind import notice, remind
from .review import needs_you
from .scoring import score
from .shell import ToolError, dns_failure, hosts
from .sources import MultiSource, ReplySource, SweepSource, failures, for_key, make_source
from .store import HERDR, UNRATED, Run
from .tools import owner_repo


APPROVALS_AFTER = 60  # seconds after a push before comparing, as GitHub takes a moment to dismiss an approval
WATCH_CALLS = "watch_calls.json"  # each repo's totals since its last watch_read
WATCH_READ_EVERY = 3600  # one event an hour, as a line a tick would soon be most of the log
DNS = "dns.json"  # why ticks are doing nothing, empty once names resolve
UNSTARTED = "unstarted.json"  # why each ticket didn't start, so it's said once and not every tick

def start_sweeps(engine: Engine, cfg: dict[str, Any]) -> None:
    """Sweeps are due by the calendar, but they queue behind the same limits and slots as tickets. One waiting for your answer isn't joined by another."""
    seen = engine.store.read(SWEEPS)
    for name, repo in cfg["repos"].items():
        for sweep, every in repo.get("sweeps", {}).items():
            if every not in (*SWEEP_EVERY, MANUAL):
                raise KeyError(f"{name}'s {sweep} sweep runs weekly, monthly or manual, not {every}")
            if every == MANUAL:
                continue
            waiting = any(r.repo == name and r.sweeping == sweep and not r.landed for r in engine.store.all())
            if waiting or engine.clock() - seen.get(f"{name}/{sweep}", {}).get("last", 0) < SWEEP_EVERY[every] or no_room(engine, cfg):
                continue
            print(f"{name}: starting the {sweep} sweep")
            try:
                begin_sweep(engine, cfg, name, sweep)
            except (Park, PipelineError, *STOPS) as failed:
                print(f"{name}: {sweep} sweep didn't start: {failed}")

def check_chat(engine: Engine, cfg: dict[str, Any], root: Path | None = None) -> None:
    """Costs tokens, so only in working hours, spaced out, and never against a limit. A failed check waits for the next, and keeps what it knew. Given the lock's folder, the agent runs outside the lock and only the save takes it."""
    chat = chat_of(cfg)
    saved = engine.store.read(CHAT)
    if chat is None or not engine.throttle.working() or engine.throttle.hold_new(0):
        return
    if engine.clock() - saved.get("checked", 0) < cfg["chat"].get("check_minutes", 30) * 60:
        return
    checked = engine.clock()
    save = (lambda work, saving=False: locked(root, work, PATIENCE, saving=saving)) if root else (lambda work, saving=False: work())
    save(lambda: engine.store.write(CHAT, engine.store.read(CHAT) | {"checked": checked}))

    def wanted(url: str) -> bool:
        try:
            return bool(repo_of(cfg, url))
        except (KeyError, ToolError):
            return False

    try:
        found = chat.find(wanted)
    except (*STOPS,) as failed:
        print(f"chat: {failed}")
        return

    def record() -> None:
        now = engine.store.read(CHAT)  # read again, as a reply sent meanwhile marks what it answered
        engine.store.write(CHAT, now | {"found": chat.seen(found, now.get("found", {}))})

    save(record, saving=True)  # the first save runs before the model call, so a busy or moved lock costs one more cheap call

def note_herdr(engine: Engine, whole: bool = False) -> None:
    """What the board says of herdr: that it gave no answer, until a tick where it is asked and answers. Kept in a file, as the board is another process. A part of a tick that asked nothing leaves it; a whole tick that asked nothing clears it."""
    reason = engine.tools.silent
    if not reason and not whole and not engine.tools.asked:
        return
    if reason != engine.store.read(HERDR).get("reason", ""):
        engine.store.write(HERDR, {"reason": reason})

def advance_talks(engine: Engine) -> None:
    """Cheap enough for a refresh: one look at each talk's agent, so one you closed is noticed without the timer."""
    engine.tools.begin_tick()
    for run in engine.store.all():
        if run.status == "running" and run.phase == "prompted" and run.current and run.current.get("interactive"):
            engine.advance(run)
    note_herdr(engine)

def advance_all(engine: Engine) -> None:
    engine.tools.begin_tick()
    for run in engine.store.all():
        run = engine.rework(engine.answered_in_pane(engine.answered_prompt(run)))  # the self-review agent goes idle once it has written the plan
        if run.status == "running":
            engine.live_tick(run)  # a live check's own step: the runs inside move, and the check can end here
        if run.status == "running":
            engine.advance(run)
    note_herdr(engine)

def resume_answers(engine: Engine) -> None:
    """Answers that waited for a slot go first, in the order they came, before any new ticket."""
    for run in sorted((r for r in engine.store.all() if r.queued_at), key=lambda r: r.queued_at):
        if engine.full():
            break
        engine.resume_answer(run)

def warm_tickets(engine: Engine) -> None:
    """The GitHub reads check_tickets makes, done before the lock so a tick holds it briefly. One that differs by then is read again live."""
    for run in engine.store.all():
        if run.fixing and run.landed == "green" and run.pr:
            try:
                engine.tools.warm("pr_state", run.pr)
            except STOPS:
                pass
            continue
        if run.status != "done" or not run.pr or run.landed or not engine.prod_due(run):
            continue
        try:
            pr = engine.tools.warm("pr_state", run.pr)
            if pr["state"] == "MERGED" and not run.merged_by:
                engine.tools.warm("timeline", run.pr)  # for the merge's own record, made once
            if pr["state"] == "MERGED" and (run.environments or ENVIRONMENTS).get(pr.get("baseRefName", run.base)) == "preprod":
                engine.tools.warm("reached", Path(run.repo_path), run.pr, pr["mergeCommit"]["oid"], engine.prod_branches(run))
        except STOPS:
            pass  # check_tickets reads it live and reports what failed

def check_tickets(engine: Engine) -> None:
    for found in engine.store.all():
        run = engine.store.load(found.repo, found.key)  # landing a delivery ends its fix runs, which an older copy would undo
        if run.reviewing and not run.claimed and not run.landed:
            run = engine.watch(run)
        if run.independent and not run.landed and run.status in ("parked", "waiting") and not any(r.repo == run.repo and r.reviewed_by == run.key for r in engine.store.all()):
            engine.drop(run, "the delivery run it reviews has restarted", person=False)  # nothing is left to read its ticket from
            continue
        if run.blocked_at:
            engine.advance(engine.unblock(run))
        elif run.status == "done" and run.pr and not run.landed:
            engine.land(run)
        elif run.fixing and run.landed == "green" and run.pr:
            engine.follow_green(run)

def compare_due(engine: Engine, entry: dict[str, Any]) -> bool:
    return bool(entry["had"]) and engine.clock() - entry["at"] >= APPROVALS_AFTER

def check_approvals(engine: Engine) -> None:
    """Lists who a push of workshop's cost an approval, once GitHub has had time to dismiss it."""
    runs = {(r.repo, r.key): r for r in engine.store.all()}
    entries = engine.store.read(APPROVALS)
    changed = False
    for url, entry in list(entries.items()):
        run = runs.get((entry["repo"], entry["key"]))
        if run is None or run.landed or run.merged_by:
            del entries[url]
            changed = True
            continue
        if not compare_due(engine, entry):
            continue
        try:
            standing = engine.tools.approvers(url)
        except STOPS as failed:  # the next tick tries again
            engine.store.event(run, "check_failed", reason=f"approvals after a push: {failed}")
            continue
        if gone := [who for who in entry["had"] if who not in standing]:
            engine.store.event(run, "approvals_lost", pr=url, who=gone)
            engine.tools.notify(f"Workshop: {run.key} lost an approval", f"A push took away the approval of {', '.join(gone)} on {url}. a on the board, or workshop rerequest {url}, asks for another review.")
        entry["lost"] = [who for who in dict.fromkeys(entry["lost"] + gone) if who not in standing]
        entry["had"], changed = [], True
        if not entry["lost"]:
            del entries[url]
    if changed:
        engine.store.write(APPROVALS, entries)

def rerequest(engine: Engine, cfg: dict[str, Any], url: str) -> None:
    """Asks again those who requested changes, and those a push cost an approval who haven't approved since."""
    url = url.rstrip("/")
    name, number = repo_of(cfg, url)
    entries = engine.store.read(APPROVALS)
    entry = entries.get(url)
    listed = entry["lost"] if entry else []
    standing = engine.tools.approvers(url) if listed else []
    lost = [who for who in listed if who not in standing]
    engine.tools.rerequest(Path(cfg["repos"][name]["path"]).expanduser(), number, lost)
    if not listed:
        return
    entry["lost"] = []  # only once GitHub has the request, so a failure leaves it offered
    if not entry["had"]:
        del entries[url]
    engine.store.write(APPROVALS, entries)
    if lost:
        engine.store.note(entry["repo"], entry["key"], "rerequested")

def restack_all(engine: Engine) -> None:
    for run in engine.store.all():
        if run.below:
            engine.restack(run)

def watched_runs(engine: Engine, cfg: dict[str, Any]) -> list[Run]:
    """The deliveries to look at: an open PR, in a repo that watches, whose watch hasn't ended."""
    entries = engine.store.read(WATCH)
    return [
        r for r in engine.store.all()
        if engine.delivered(r) and not r.merged_by and cfg.get("repos", {}).get(r.repo, {}).get("watch") and entries.get(r.pr, {}).get("ended", "") in ("", "turned off")
    ]

def warm_watched(engine: Engine, cfg: dict[str, Any]) -> dict[str, str]:
    """The GitHub reads watch_prs and check_approvals make, batched before the lock, and why each repo's batch failed."""
    runs = {(r.repo, r.key): r for r in engine.store.all()}
    due = [
        url for url, entry in engine.store.read(APPROVALS).items()
        if (run := runs.get((entry["repo"], entry["key"]))) and not run.landed and not run.merged_by and compare_due(engine, entry)
    ]
    return engine.tools.read_watched([*(r.pr for r in watched_runs(engine, cfg)), *due], due)

@dataclass
class Batch:
    """What the batched read did before the lock: why each GitHub repo's failed, and the calls it made."""

    failed: dict[str, str] = field(default_factory=dict)
    calls: Counter[str] = field(default_factory=Counter)

def count_watch(engine: Engine, watched: list[Run], calls: Counter[str], failed: dict[str, str]) -> None:
    """Adds this tick to each watched repo's totals, and logs them once an hour."""
    if not watched:
        return
    state, now = engine.store.read(WATCH_CALLS), engine.clock()
    for name in dict.fromkeys(r.repo for r in watched):
        where = {owner_repo(r.pr) for r in watched if r.repo == name}
        total = state.get(name) or {"ticks": 0, "calls": 0, "fell_back": 0, "since": now}
        total["ticks"] += 1
        total["calls"] += sum(calls[w] for w in where)
        total["fell_back"] += any(w in failed for w in where)
        if now - total["since"] >= WATCH_READ_EVERY:
            engine.store.note(name, "watch", "watch_read", ticks=total["ticks"], calls=total["calls"], fell_back=total["fell_back"])
            total = {"ticks": 0, "calls": 0, "fell_back": 0, "since": now}
        state[name] = total
    engine.store.write(WATCH_CALLS, state)

def end_watches(engine: Engine, cfg: dict[str, Any]) -> None:
    """Ends the watch on a PR that's over, or whose repo has turned it off, and forgets those that landed."""
    runs = {(r.repo, r.key): r for r in engine.store.all()}
    entries = engine.store.read(WATCH)
    changed = False
    for url, entry in list(entries.items()):
        run = runs.get((entry["repo"], entry["key"]))
        over = "removed" if run is None else run.landed or ("merged" if run.merged_by else "")
        why = over or ("" if cfg.get("repos", {}).get(entry["repo"], {}).get("watch") else "turned off")
        if why and not entry["ended"]:
            engine.store.note(entry["repo"], entry["key"], "watch_stopped", reason=why)
            entry["ended"], changed = why, True
        if run is None or run.landed:
            del entries[url]
            changed = True
    if changed:
        engine.store.write(WATCH, entries)

@dataclass
class Look:
    """What one look found about a merged PR. closed is None where the ticket couldn't be read."""

    merged: outcomes.Merged
    at: float
    failed: list[str] = field(default_factory=list)
    reverted: str = ""
    fixes: list[str] = field(default_factory=list)
    closed: bool | None = None

def look_outcomes(engine: Engine, cfg: dict[str, Any]) -> list[Look]:
    """The reads check_outcomes needs, at most every 6 hours. They change nothing, so a tick makes them before the lock."""
    now, state = engine.clock(), engine.store.read(outcomes.STATE)
    if now - state.get("looked", 0) < outcomes.EVERY:
        return []
    waiting = [m for m in outcomes.due(engine.store.history(), now) if m.repo in cfg.get("repos", {})]
    if not waiting:
        return []
    engine.store.write(outcomes.STATE, state | {"looked": now})  # first, so a failure isn't tried again every tick
    logs: dict[str, list[tuple[str, float, str]] | Exception] = {}
    found = []
    for merged in waiting:
        look, repo = Look(merged, now), cfg["repos"][merged.repo]
        where, number = owner_repo(merged.pr), merged.pr.rstrip("/").rsplit("/", 1)[-1]
        commit, reverted = merged.event.get("commit", ""), []
        if merged.repo not in logs:
            try:
                since = min(m.at for m in waiting if m.repo == merged.repo)
                logs[merged.repo] = engine.tools.base_log(Path(repo["path"]).expanduser(), repo.get("base", "main"), since)
            except STOPS as failed:
                logs[merged.repo] = failed
        commits = logs[merged.repo]
        if isinstance(commits, Exception):
            look.failed.append(f"reverts of {merged.pr}: {commits}")
        else:
            reverted = outcomes.reverts(commits, where, number, commit, merged.at)
            look.reverted = reverted[0][0] if reverted else ""
        try:
            source = make_source(merged.repo, repo, cfg.get("jira", {}))
            timeline = engine.tools.timeline(merged.pr) + (source.timeline(merged.key) if hasattr(source, "timeline") else [])
            look.fixes = list(dict.fromkeys(outcomes.fixes(timeline, where, number, commit, merged.at, reverted)))
        except STOPS as failed:
            look.failed.append(f"fixes after {merged.pr}: {failed}")
        try:
            look.closed = make_source(merged.repo, repo, cfg.get("jira", {})).closed(merged.key)
        except STOPS as failed:
            look.failed.append(f"ticket of {merged.pr}: {failed}")
        found.append(look)
    return found

def check_outcomes(engine: Engine, cfg: dict[str, Any], looked: list[Look] | None = None) -> None:
    """Logs what became of merged PRs, each thing once, as the log says what's already noted."""
    looked = look_outcomes(engine, cfg) if looked is None else looked
    if not looked:
        return
    history = engine.store.history()
    noted = {(e["type"], e["repo"], e["pr"], e.get("fix", "")) for e in history if e["type"] in ("reverted", "followed_up", "reopened")}
    auto = {(e["repo"], e["pr"]): e["source"] for e in history if e["type"] == "auto_approved"}
    state = engine.store.read(outcomes.STATE)
    closed: dict[str, float] = state.get("closed", {})  # each PR whose ticket it saw closed, and when it last did
    for look in looked:
        repo, key, pr = look.merged.repo, look.merged.key, look.merged.pr
        for reason in look.failed:
            engine.store.note(repo, key, "check_failed", reason=reason)
        if look.reverted and ("reverted", repo, pr, "") not in noted:
            engine.store.note(repo, key, "reverted", pr=pr, commit=look.reverted)
            if source := auto.get((repo, pr)):  # the revert itself rules the source out, so this only tells you
                engine.tools.notify(f"Workshop: {key} reverted", f"{pr} was auto-approved and is reverted, so auto-approve is off for {repo}/{source}. workshop reset-auto {repo} {source} turns it on again.")
        for fix in look.fixes:
            if ("followed_up", repo, pr, fix) not in noted:
                engine.store.note(repo, key, "followed_up", pr=pr, fix=fix)
        # Only after it was seen closed: a Markdown source never says closed, and some Jira setups don't close on a merge.
        # That sighting has to be inside the window, not this one, so a last look can find what was reopened just before the end.
        if look.closed:
            closed[pr] = look.at
        elif look.closed is False and pr in closed and closed[pr] <= look.merged.at + outcomes.WINDOW and ("reopened", repo, pr, "") not in noted:
            engine.store.note(repo, key, "reopened", pr=pr)
    seen = {look.merged.pr for look in looked}
    engine.store.write(outcomes.STATE, state | {"closed": {pr: at for pr, at in closed.items() if pr in seen}})

def look_again(engine: Engine, before: float, looked: list[Look]) -> None:
    """For a look no tick could log, so the next one makes it again rather than in 6 hours."""
    state = engine.store.read(outcomes.STATE)
    if looked and state.get("looked") == looked[0].at:  # not where another has looked since
        engine.store.write(outcomes.STATE, state | {"looked": before})

def watch_facts(engine: Engine, cfg: dict[str, Any], run: Run, head: str) -> Facts:
    work, active = Path(run.worktree), running(engine)
    return Facts(
        on=True,
        days=cfg["repos"][run.repo].get("watch_days", WATCH_DAYS),
        now=engine.clock(),
        stacked=bool(run.below),
        other_run=engine.other_run(run),
        working=engine.tools.agent_status(run.agent) in ("working", "blocked"),
        rework=(engine.store.files(run) / "rework.md").exists(),
        # A checkout that isn't at the PR's head, say after someone else's push, would get a fix it can't push.
        unfinished=bool(run.worktree) and bool(engine.tools.tracked_changes(work) or engine.tools.unpushed(work, run.branch) or engine.tools.head(work) != head),
        full=len(active) >= cfg.get("max_active", 2) or bool(engine.throttle.hold_new(len(active))),  # not max_waiting, as a fix shrinks that pile
        replying=any(r.replying and r.pr == run.pr and not r.landed and not r.replied for r in engine.store.all()),
    )

def hold_thread(engine: Engine, run: Run, entry: dict[str, Any], thread: str, reason: str, why: str) -> dict[str, Any]:
    """Ends the watch on one thread and tells you, once."""
    entry = entry | {"held": entry.get("held", {}) | {thread: reason}}
    engine.keep_watched(run.pr, entry)
    engine.store.event(run, "thread_held", thread=thread, reason=reason)
    engine.tools.notify(f"Workshop: {run.key} needs you", why)
    return entry

def hear_comments(engine: Engine, cfg: dict[str, Any], run: Run, entry: dict[str, Any]) -> tuple[dict[str, Any], dict[str, list[int]]]:
    """The entry, and the comments waiting for a reply. A failed read or lookup marks nothing as seen, so the next tick tries again."""
    try:
        found = engine.tools.conversation(run.pr)
        for reply_run in [r for r in engine.store.all() if r.replying and r.pr == run.pr]:
            for comment in needs_you(engine.store.files(reply_run) / "replies.json"):
                thread = thread_of(found, comment)
                if thread and thread not in entry.get("held", {}):
                    entry = hold_thread(engine, run, entry, thread, "needs you", f"A comment asks for more than a reply, see its report: {run.pr}")
        if "seen" not in entry:  # what was said before the watch began isn't its to answer
            entry = entry | {"seen": comment_ids(found)}
            engine.keep_watched(run.pr, entry)
            return entry, {}
        trusted, _ = ReplySource(Path(run.repo_path), cfg["repos"][run.repo].get("bots", [])).said(run.key, found)
        return entry, waiting(trusted, found["viewer"], entry)
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"comments: {failed}")
        return entry, {}

def watch_prs(engine: Engine, cfg: dict[str, Any], batch: Batch | None = None, earlier: Counter[str] | None = None) -> None:
    """One look at each watched PR, starting a fix or a reply where one is due. Earlier is the calls this tick's watch made before this."""
    batch = batch or Batch()
    before = Counter(engine.tools.reads)
    end_watches(engine, cfg)
    watched = watched_runs(engine, cfg)
    for run in watched:
        if why := batch.failed.get(owner_repo(run.pr)):
            engine.store.event(run, "check_failed", reason=f"batched PR read: {why}")
        entry = engine.store.read(WATCH).get(run.pr)
        if entry is None or entry["ended"]:  # turned back on, it gets its days again, though not its pushes
            entry = (entry or fresh(run.repo, run.key, engine.clock())) | {"since": engine.clock(), "ended": ""}
            entry.pop("seen", None)  # nor is what was said while it was off
            engine.keep_watched(run.pr, entry)
            engine.store.event(run, "watching")
        try:
            health = engine.tools.health(run.pr)
            entry = cleared(entry, health)
            engine.keep_watched(run.pr, entry)
            facts = watch_facts(engine, cfg, run, health["head"])
        except STOPS as failed:
            engine.store.event(run, "check_failed", reason=str(failed))
            continue
        waits: dict[str, list[int]] = {}
        if decide(health, entry, facts)[0] != "stop":
            entry, waits = hear_comments(engine, cfg, run, entry)
        action, why = decide(health, entry, facts, waits)
        if action == "stop":
            engine.keep_watched(run.pr, entry | {"ended": why})
            engine.store.event(run, "watch_stopped", reason=why)
            if why == "days up":
                engine.tools.notify(f"Workshop: {run.key} is no longer watched", f"Its days are up, and it's still open: {run.pr}")
        elif action == "spent":
            # Marked as tried, so you're told once for this head.
            engine.keep_watched(run.pr, entry | {"tried": entry["tried"] | {why: health["head"]}})
            what = "It conflicts" if why == "conflict" else "CI is red"
            pushed = ", ".join(tried["commit"][:12] for tried in entry["pushes"][why])
            engine.tools.notify(f"Workshop: {run.key} needs you", f"{what} again after three pushes ({pushed}), so the watch starts no more fixes for that: {run.pr}")
        elif action == "held":
            hold_thread(engine, run, entry, why, "three tries", f"A thread has had three replies, so the watch leaves it to you: {run.pr}")
        elif action:
            # Recorded first, so a start that fails isn't tried again every tick, and a comment that needs no answer isn't heard twice.
            if action == "reply":
                tries = entry.get("tries", {})
                entry = entry | {"seen": [*entry["seen"], *(comment for new in waits.values() for comment in new)], "tries": tries | {thread: tries.get(thread, 0) + 1 for thread in waits}}
            else:
                entry = entry | {"tried": entry["tried"] | {action: health["head"]}}
            engine.keep_watched(run.pr, entry)
            what, begin_it = ("reply", begin_reply) if action == "reply" else (f"{action} fix", begin_fix_conflict if action == "conflict" else begin_fix_ci)
            print(f"{run.repo}: starting the {what} on {run.pr}")
            try:
                begin_it(engine, cfg, run.pr)
            except (Park, PipelineError, *STOPS) as failed:
                print(f"{run.repo}: the {what} on {run.pr} didn't start: {failed}")
                engine.store.event(run, "check_failed", reason=f"The {what} didn't start: {failed}")
                engine.tools.notify(f"Workshop: {run.key}'s {what} didn't start", f"{failed} {run.pr}")
    count_watch(engine, watched, batch.calls + (earlier or Counter()) + (Counter(engine.tools.reads) - before), batch.failed)

def start_reviews(engine: Engine, cfg: dict[str, Any]) -> None:
    """One independent review for each drafted PR whose cell asks for one, then a reply run for each blocking verdict. Both obey max_active and the usage limits, and neither needs the watch."""
    for run in engine.store.all():
        if not (run.wants_review and not run.reviewed_by and engine.reviewable(run)):
            continue
        if no_room(engine, cfg):
            return
        print(f"{run.repo}: starting the independent review of {run.pr}")
        try:
            begin_independent(engine, cfg, run)
        except (Park, PipelineError, *STOPS) as failed:
            engine.store.event(run, "check_failed", reason=f"The independent review didn't start: {failed}")
            engine.tools.notify(f"Workshop: the independent review of {run.key} didn't start", f"{failed} {run.pr}")
    for run in engine.store.all():
        found = engine.blocking(run) if run.independent and run.landed == "reviewed" and not run.offered and not run.handed else {}
        if not found:
            continue
        if no_room(engine, cfg):
            return
        run.handed = True  # first, so a start that fails isn't tried again every tick
        engine.save(run)
        print(f"{run.repo}: starting a reply on {run.pr} for the independent review's finding")
        try:
            begin_reply(engine, cfg, run.pr, "\n\n".join(found.values()))
            engine.store.event(run, "independent_reply", pr=run.pr, findings=list(found))
        except (Park, PipelineError, *STOPS) as failed:
            engine.store.event(run, "check_failed", reason=f"The reply to the independent review didn't start: {failed}")
            engine.tools.notify(f"Workshop: the reply to {run.key} didn't start", f"{failed} {run.pr}")

def look_after(engine: Engine, cfg: dict[str, Any]) -> None:
    """Every 5 minutes, with no API calls: reminds you of what's waited, and puts each run's state back in herdr's sidebar, which forgets it on a restart."""
    now = time.time()
    standing = Standing.of(engine.store, engine.reviewable, now, cfg.get("done_hours", DONE_HOURS))
    standing.keep(engine.store)
    for run in engine.store.all():
        engine.show(run, standing.sidebar(run))
    noticed = notice(engine.store, standing, now, engine.tools.notify, work_of(cfg))
    remind(engine.store, standing.waiting(), now, engine.tools.notify, work_of(cfg), noticed)

def consult_lead(engine: Engine, cfg: dict[str, Any]) -> list[tuple[str, str, str, dict[str, Any]]]:
    """The lead agent's looks, which change no run, so they run outside the lock."""
    found: list[tuple[str, str, str, dict[str, Any]]] = []
    settings = cfg.get("lead", {})
    for run in engine.store.all():
        if seen := lead.consult(engine, run, settings):
            found.append((run.repo, run.key, "question", seen))
        elif stop := lead.consult_stopped(engine, run, settings):
            found.append((run.repo, run.key, "stop", stop))
    if proposed := lead.consult_proposals(engine, settings):
        found.append(("", "", "decisions", proposed))
    if weekly := digest.consult(engine, work_of(cfg)):
        found.append(("", "", "digest", weekly))
    found += [("", "", "reconcile", landing) for landing in reconcile.consult(engine, cfg)]
    found += [("", "", "follow-ups", drafted) for drafted in followups.consult(engine, cfg)]
    return found

def ask_lead(engine: Engine, cfg: dict[str, Any], consulted: list[tuple[str, str, str, dict[str, Any]]] | None = None) -> None:
    """Applies what the lead agent found, only where the run still asks the same thing: you may have answered meanwhile."""
    for repo, key, kind, found in consult_lead(engine, cfg) if consulted is None else consulted:
        if kind == "decisions":
            lead.settle_proposals(engine, found)
            continue
        if kind == "digest":
            digest.settle(engine, found)
            continue
        if kind == "reconcile":
            reconcile.settle(engine, found)
            continue
        if kind == "follow-ups":
            followups.settle(engine, found)
            continue
        run = engine.store.load(repo, key)
        if kind == "question" and lead.question(run) == found["question"]:
            lead.settle(engine, run, found)
        elif kind == "stop" and lead.still(engine, run, found["seen"]):
            lead.settle_stopped(engine, run, found)

def name_check(engine: Engine, cfg: dict[str, Any]) -> bool:
    """Whether a host doesn't resolve, so a tick would only fail at each read. Logged when the reason changes, so once an outage."""
    missing = engine.tools.unresolved(hosts(cfg))
    reason = dns_failure(missing) if missing else ""
    if reason != engine.store.read(DNS).get("reason", ""):
        engine.store.note("workshop", "dns", "unresolved", reason=reason)
        engine.store.write(DNS, {"reason": reason})
        print(f"{reason}, so this tick did nothing" if reason else "DNS resolves again")
    return bool(missing)

def timed_tick(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    """Reads that change nothing run outside the lock, so what you ask for meanwhile waits less. The board polls after, even when the workshop is full. Nothing runs while a host doesn't resolve."""
    # Outside the lock, as a lookup has no timeout of its own.
    if name_check(engine, cfg):
        return
    read_limits(engine)
    warm_tickets(engine)
    before = Counter(engine.tools.reads)
    failed = warm_watched(engine, cfg)
    batch = Batch(failed, Counter(engine.tools.reads) - before)
    looked_before = engine.store.read(outcomes.STATE).get("looked", 0)
    looked = look_outcomes(engine, cfg)
    consulted = consult_lead(engine, cfg)
    check_chat(engine, cfg, root)
    started, waited = time.monotonic(), []

    def turn() -> None:
        if waited:
            engine.tools.cool()  # what was read before the wait is old, so each PR is read as it is now
        tick(engine, cfg, consulted, looked, batch)
        workstream_lead.collect(engine)

    if locked(root, turn, TICK_WAIT, "tick", lambda _: waited.append(1)):
        print(f"Held the lock for {time.monotonic() - started:.1f}s")
    else:
        look_again(engine, looked_before, looked)
    poll(cfg, engine.store)
    sync_checkouts(engine, cfg)  # after the poll, as a slow remote holds nothing else up
    score(engine, cfg, root)  # last, as its model calls hold nothing else up

def tick(engine: Engine, cfg: dict[str, Any], consulted: list[tuple[str, str, str, dict[str, Any]]] | None = None, looked: list[Look] | None = None, batch: Batch | None = None) -> None:
    """Move every run on, then start ready tickets while there's room. Polling costs no tokens, except the lead agent's look at a new question or stop. Given what the lead agent found outside the lock, the chat check ran there too."""
    engine.acts = acts_of(cfg)
    set_room(engine, cfg)
    engine.retry_writes()
    advance_all(engine)
    resume_answers(engine)
    for run in engine.store.all():
        lead.resume(engine, run)
    ask_lead(engine, cfg, consulted)
    check_tickets(engine)
    clear_unrated(engine, cfg)
    before = Counter(engine.tools.reads)
    check_approvals(engine)
    approvals = Counter(engine.tools.reads) - before
    finish_merges(engine, cfg)
    forget_updates(engine)
    restack_all(engine)
    watch_prs(engine, cfg, batch, approvals)
    check_outcomes(engine, cfg, looked)
    start_reviews(engine, cfg)
    if consulted is None:
        check_chat(engine, cfg)
    start_ready(engine, cfg)
    start_sweeps(engine, cfg)
    note_herdr(engine, whole=True)  # last, as watch_prs and the rest ask herdr too

def clear_unrated(engine: Engine, cfg: dict[str, Any]) -> None:
    """Drops the Needs you row of a ticket that has both labels, has started, has closed or has left the queue. One listing answers for all the rows of a repo."""
    repos: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for ref, entry in engine.store.read(UNRATED).items():
        name, _, key = ref.partition("/")
        if name in cfg["repos"] and not engine.store.exists(name, key):
            repos.setdefault(name, []).append((key, entry))
        else:
            forget_unrated(engine, ref)
    for name, rows in repos.items():
        try:
            source = prepare_source(cfg, name)
            listed = {item.key: item for item in source.ticket.backlog()}
            unread = bool(failures(source.ticket))  # a source that failed looks like an empty queue
        except STOPS:
            continue
        for key, entry in rows:
            ref, item = f"{name}/{key}", listed.get(key)
            try:
                if item is None and SweepSource(source.ticket, "", []).filed_closed(key):
                    forget_unrated(engine, ref)
                    continue
                held = source.held_in(item.labels if item else source.ticket.labels(key))
                if all(len(found) == 1 for found in held.values()):
                    forget_unrated(engine, ref)
                elif item.queued if item else key in source.ticket.ready():
                    if not entry.get("queued"):
                        engine.store.write(UNRATED, engine.store.read(UNRATED) | {ref: entry | {"queued": True}})
                elif entry.get("queued") and not unread:
                    forget_unrated(engine, ref)
            except STOPS:
                continue

def why_unstarted(pipeline: str, failed: Exception) -> str:
    """The error, after the pipeline's name where the fault is the pipeline's and its text doesn't name it or a profile cell."""
    said = str(failed)
    faulty = isinstance(failed, PipelineError) or isinstance(failed.__cause__, PipelineError)  # a missing prompt arrives as a Park
    named = said.startswith((f"{pipeline}:", f"{pipeline}.", "profiles.", "profiles ")) or f"{pipeline}.toml" in said or said.endswith(f" {pipeline}")
    return f"{pipeline} pipeline: {said}" if faulty and not named else said

def start_ready(engine: Engine, cfg: dict[str, Any]) -> None:
    """A ticket or a repo that can't start says why in skipped.json, and the rest go on."""
    if no_room(engine, cfg):
        return
    skipped: dict[str, str] = queue_held(cfg)
    said, failing = engine.store.read(UNSTARTED), {}
    for name, repo in cfg["repos"].items():
        source = make_source(name, repo, cfg.get("jira", {}))
        ready = source.ready()
        # A repo with several sources notes each that failed, and starts from the rest.
        skipped |= {f"{name}/{prefix}": why for prefix, why in failures(source).items()}
        checked: dict[str, str] = {}  # what's wrong with each pipeline looked at, or nothing
        listing = functools.cache(lambda source=source: {item.key: item for item in source.backlog()})
        for key in engine.in_order(name, ready):
            if key not in ready or engine.store.exists(name, key) or being_prepared(engine, name, key):
                continue
            if held := open_prs_held(engine, cfg, name):
                skipped[f"{name}/{key}"] = held  # by ticket, which status and the board's Backlog both look up
                continue
            below, ticket = None, f"{name}/{key}"
            settings = for_key(repo, key)
            pipeline = settings.get("pipeline", "ticket")
            try:
                if waits := still_waits(engine, cfg, name, key, listing):
                    skipped[ticket] = waits
                    if ticket in said:
                        failing[ticket] = said[ticket]
                    continue
                if (reason := source.guard(key)) and not (below := stack_on(engine, repo, name, reason, key)):
                    skipped[ticket] = reason
                    continue
                if pipeline not in checked:  # before "starting" is said, and once, so a bad file is one line however many tickets are ready
                    try:
                        ticket_pipeline(name, settings)
                        checked[pipeline] = ""
                    except (PipelineError, OSError) as failed:
                        where = f"nothing from {key.partition(':')[0]}" if "pipeline" in settings and "sources" in repo else "nothing"
                        print(f"{name}: {where} starts here, {failed}")
                        checked[pipeline] = why_unstarted(pipeline, failed)
                if checked[pipeline]:
                    skipped[ticket] = checked[pipeline]
                    continue
                if held := overlap_held(engine, cfg, name, key, below):
                    skipped[ticket] = held
                    continue
                try:  # after every other hold, so a ticket that waits costs no read
                    found = rate(engine, cfg, name, key, patient=True)
                except ReadsPaused as paused:
                    skipped[ticket] = str(paused)
                    continue
                except Unrated as unrated:
                    skipped[ticket] = failing[ticket] = str(unrated)
                    if said.get(ticket) != failing[ticket]:
                        print(f"{name}: {key} didn't start, {failing[ticket]}")
                    if unrated.after_read:
                        if no_room(engine, cfg):
                            save_skipped(skipped)
                            engine.store.write(UNSTARTED, said | failing)
                            return
                        ready = source.ready()
                    continue
                if found.read:  # the lock was let go, so what was read before is read again
                    if no_room(engine, cfg):
                        save_skipped(skipped)
                        engine.store.write(UNSTARTED, said | failing)
                        return
                    ready = source.ready()
                    if engine.store.exists(name, key) or being_prepared(engine, name, key) or key not in ready:
                        continue
                    below = None  # the blocker can have merged
                    if (reason := source.guard(key)) and not (below := stack_on(engine, repo, name, reason, key)):
                        skipped[ticket] = reason
                        continue
                    if held := open_prs_held(engine, cfg, name) or overlap_held(engine, cfg, name, key, below):
                        skipped[ticket] = held
                        continue
                try:  # here and not around begin, so one ticket's floor never stops the rest
                    floor = floor_of(engine, cfg, name, key)
                except (BadFloor, Unrated) as bad:  # the floor reads the labels again, which others can change
                    skipped[ticket] = str(bad)
                    continue
            except LockLost:
                raise  # nothing more starts without the lock
            except STOPS as failed:
                if not isinstance(source, MultiSource):
                    raise
                skipped[ticket] = str(failed)  # its source can't be read, and the others still start
                continue
            if ticket not in said:  # one that failed last time is quiet until it starts or its reason changes
                print(f"{name}: starting {key}" + (f" on {below.key}" if below else ""))
            try:
                begin(engine, cfg, name, key, below=below, floor=floor)
            except (Park, PipelineError) as failed:  # both come before the claim, so the next tick can just try again
                skipped[ticket] = failing[ticket] = why_unstarted(pipeline, failed)
                if said.get(ticket) != failing[ticket]:
                    print(f"{name}: {key} didn't start, {failing[ticket]}")
                continue
            if said.pop(ticket, None):
                print(f"{name}: started {key}")
            if no_room(engine, cfg):
                save_skipped(skipped)
                engine.store.write(UNSTARTED, said | failing)  # those this tick didn't reach keep theirs
                return
    save_skipped(skipped)
    engine.store.write(UNSTARTED, failing)
