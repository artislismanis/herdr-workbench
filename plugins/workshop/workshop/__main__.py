"""Usage: workshop tick | advance | start <repo> <key> [--override] [--restart] | status [--json] | needs-you [--json] | explain [--json] <[repo/]key> | resume <[repo/]key> | pr <url> [--claimed|--silent] | reply <url> | fix-ci <url> | fix-conflict <url> | talk <[repo/]key> | merge <url> [sha] | merge-listed <[repo/]key> | merge-after <[repo/]key> [order] | claim <[repo/]key> | review <[repo/]key> | pr-context <[repo/]key> | ci <[repo/]key> | follow-up <[repo/]key> <file> | sample | prepare <[repo/]key or idea> [--small|--medium|--large] | size <[repo/]key or idea> | sweep <repo> <name> | finish | approve <[repo/]key> | reject <[repo/]key> <note> | answer <[repo/]key> <text> | keep <[repo/]key> <text> | retry <[repo/]key> [note] | pass <[repo/]key> [note] | drop <[repo/]key> [reason] | tidy <[repo/]key> | list [--json] | doctor [--no-launch] [--probe] | schedule [<every>|off] | stats [--json] | refresh | board | open-board | lead"""

import fcntl
import json
import os
import subprocess
import sys
import termios
import time
import tomllib
import tty
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import lead, outcomes, sizing, tools
from .backlog import SNAPSHOT, github_repo, poll
from .board import show
from .boardview import Work, full_pile, heading, waiting
from .chat import CHAT, Chat
from .doctor import doctor
from .engine import APPROVALS, ENVIRONMENTS, MANUAL, PREFIX, PROMPT_MINUTES, QUIET_MINUTES, STOPS, ci_state, SWEEP_EVERY, SWEEPS, WATCH, Engine, Park
from .engine_base import MERGE_HEADS, MERGES, listed_prs, merge_heads
from .finishing import DECIDED, SHOWN_SECONDS, awaits_go, finish, finish_choices, finish_reply, finish_review, here, offer_reply, pick, post_review, refresh_soon, step_away
from .keep import WATCH_DAYS, Facts, cleared, comment_ids, decide, fresh, thread_of, waiting
from .launch import FOLLOW_UP_FIELDS, PATIENCE, STACK_DEPTH, TICKET_KEY, TITLE, agent_token, bad_budget, bad_budget_stop, bad_commands, bad_liveness, bad_queue, bad_watch, begin, begin_fix_ci, begin_fix_conflict, begin_prepare, begin_reply, begin_review, begin_sweep, being_prepared, budget_for, budget_stops_for, chat_of, config, config_path, find_ticket, flaky_for, follow_up, locked, no_room, prepare_source, qa_minutes_for, quarantine_after_for, queue_held, read_limits, repo_of, review_settings, running, save_skipped, source_for, stack_on, state_root, take_suggestion, waited, work_of, your_pile
from .pipeline import PipelineError, load
from .remind import remind
from .review import needs_you
from .schedule import schedule
from .shell import ToolError, run, run_json
from .sources import CLAIMS, CiSource, MarkdownSource, PrepareSource, PullRequestSource, ReplySource, Source, SweepSource, make_source
from .stats import stats, stats_data
from .store import SIZING, Run, Store, run_fields
from .system import Meter, agents_open
from .throttle import Throttle, hours_of, usage_path
from .tick import APPROVALS_AFTER, WATCH_CALLS, Batch, Look, advance_all, advance_talks, ask_lead, check_approvals, check_chat, check_outcomes, check_tickets, consult_lead, end_watches, hear_comments, hold_thread, look_after, look_again, look_outcomes, name_check, rerequest, restack_all, start_ready, start_sweeps, tick, timed_tick, warm_tickets, warm_watched, watch_facts, watch_prs, watched_runs
from .tools import Tools, temp_folder
from .usage import sample


# Commands that print JSON on --json. Only these take the flag out of argv: retry, pass and drop join the rest into a note, which the flag mustn't lose a word from.
JSON_COMMANDS = {"status", "needs-you", "explain", "list", "stats"}
SIZE_FLAGS = {"--small": "S", "--medium": "M", "--large": "L"}
# Each command and how many arguments it needs.
COMMANDS = {"tick": 0, "advance": 0, "start": 2, "status": 0, "needs-you": 0, "explain": 1, "resume": 1, "pr": 1, "reply": 1, "fix-ci": 1, "fix-conflict": 1, "talk": 1, "rerequest": 1, "merge": 1, "merge-listed": 1, "merge-after": 1, "claim": 1, "review": 1, "pr-context": 1, "ci": 1, "follow-up": 2, "prepare": 1, "size": 1, "sample": 0, "sweep": 2, "finish": 0, "approve": 1, "reject": 2, "answer": 2, "keep": 2, "retry": 1, "pass": 1, "drop": 1, "tidy": 1, "list": 0, "doctor": 0, "schedule": 0, "stats": 0, "refresh": 0, "board": 0, "open-board": 0, "lead": 0}


def head_moved(engine: Engine, repo: str, url: str, approved: str, head: str) -> tools.HeadMoved:
    refusal = tools.HeadMoved(url, approved, head)
    log_refusal(engine, repo, refusal)
    return refusal


def log_refusal(engine: Engine, repo: str, refusal: tools.HeadMoved) -> None:
    run = next((r for r in engine.store.all() if r.pr == refusal.url), None)
    engine.store.note(repo, run.key if run else "merge", "merge_refused", pr=refusal.url, approved=refusal.approved, head=refusal.head)


def merge(engine: Engine, cfg: dict[str, Any], url: str, sha: str = "") -> str:
    """With admin override where the repo's table says merge = "admin", so you can merge alone. GitHub records who.

    Only the commit at sha, the one you were shown. Without it, the one its checks are read at here.
    """
    repo = repo_of(cfg, url)[0]
    head, checks = engine.tools.checks(url)
    if sha and sha != head and not (len(sha) >= 7 and head.startswith(sha)):
        raise head_moved(engine, repo, url, sha, head)
    admin = cfg["repos"][repo].get("merge") == "admin"
    if not admin and engine.tools.pr_state(url)["reviewDecision"] != "APPROVED":
        raise ToolError(f'{url} isn\'t approved. merge = "admin" in its repo\'s table merges it without.')
    # Admin override skips GitHub's own rules, so these stand in for them.
    if (state := ci_state(checks)) in ("failed", "pending"):
        raise ToolError(f"{url} has checks {state}. Merge once they pass.")
    if below := next((r.below for r in engine.store.all() if r.pr == url and r.below), ""):
        raise ToolError(f"{url} sits on the PR for {below}. Merge that one first.")
    if order := next((r for r in engine.store.all() if r.pr == url and r.merge_after), None):
        raise ToolError(f"{order.key} merges only after: {order.merge_after} Once that's true, clear it with workshop merge-after {order.repo}/{order.key}.")
    if threads := engine.tools.open_threads(url):
        raise ToolError(f"{url} has {threads} open thread{'s' * (threads > 1)}. Resolve them first.")
    try:
        engine.tools.merge(url, admin, head)
    except tools.HeadMoved as refusal:
        log_refusal(engine, repo, refusal)
        raise
    if run := next((r for r in engine.store.all() if r.pr == url and r.status == "done" and not r.landed), None):
        engine.land(run)  # at once, rather than at the next tick
    return f"Merged {url}" + (" with admin override." if admin else ".")


def merge_after(engine: Engine, run: Run, order: str) -> str:
    """An order a design or a person sets, such as a merge that waits for a build. Workshop's own merge holds to it, but a merge on GitHub doesn't."""
    run.merge_after = order.strip()
    engine.store.event(run, "merge_order", order=run.merge_after)
    engine.save(run)
    return f"{run.key} merges only after: {run.merge_after}" if run.merge_after else f"{run.key} has no merge order now."


def merge_listed(engine: Engine, cfg: dict[str, Any], run: Run) -> str:
    """The PRs a run listed, approved and merged on your go. The agent never does it, so auto mode has nothing to refuse.

    Each merges only at the head recorded when you were asked. One that has moved, or has none, is asked about again, once.
    """
    folder = engine.store.files(run)
    if not (urls := listed_prs(folder)):
        raise ToolError(f"{run.key} lists no PRs to merge.")
    heads = merge_heads(folder)
    done, failed = list(heads.get("done", [])), list(heads.get("failed", []))  # from before it asked again
    moved: dict[str, tuple[str, str]] = {}  # each one's head now, and why it wasn't merged
    for url in urls:
        try:
            if engine.tools.pr_state(url)["state"] != "MERGED":
                approved, head = heads.get(url, ""), engine.tools.checks(url)[0]
                if not approved:
                    moved[url] = head, "no commit was recorded when you were asked"
                    continue
                # An approval goes on whatever is there, so a push already made stops before yours does.
                if head != approved:
                    raise head_moved(engine, repo_of(cfg, url)[0], url, approved, head)
                engine.tools.approve(url, f"{engine.mark}Approved for {run.key} on your go in workshop.")
                merge(engine, cfg, url, approved)
            done.append(url)
        except tools.HeadMoved as refusal:
            moved[url] = refusal.head, str(refusal)
        except STOPS as stop:
            failed.append(f"{url}: {' '.join(str(stop).split())}")
    if moved and not heads.get("reasked"):
        (folder / MERGES).write_text("".join(f"{url}\n" for url in moved), encoding="utf-8")
        record = {url: head for url, (head, _) in moved.items()} | {"reasked": True, "done": done, "failed": failed}
        (folder / MERGE_HEADS).write_text(json.dumps(record, indent=2), encoding="utf-8")
        brief = asked_again(run, {url: head for url, (head, _) in moved.items()}, heads, done, failed)
        engine.ask_again(run, brief)
        return brief
    failed += [f"{url}: {why}" for url, (_, why) in moved.items()]
    (folder / MERGES).unlink()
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
        f"What: merging the PRs {run.key} listed.",
        "Why: your go merges only the commit you were shown.",
        f"Background: {' '.join([merged, *changed, *others])}",
        "Bottom line: look at what's there now, then approve and merge it.",
        f"Ask: Approve and merge {asks}?",
    ])


def take_me_to(engine: Engine, run: Run) -> None:
    """You asked for this talk, and it needs you now."""
    print(engine.explain(run))
    try:
        engine.tools.focus(run.pane)
    except STOPS:
        pass  # g on the board still goes there


def size_ticket(engine: Engine, cfg: dict[str, Any], asked: str, root: Path) -> None:
    """Saves what the board needs to ask a ticket's size, under the words it asked with. The model is only read from where no label says."""
    name, key = find_ticket(engine, cfg, asked)
    source, prep = prepare_source(cfg, name), f"prep-{key}"
    new = not source.stages(prep) and not source.in_queue(prep)  # past new, there's no size to ask
    entry = {"ticket": f"{name}/{key}", "size": "", "why": "", "label": False, "ask": new}
    if new:
        if being_prepared(engine, name, key):
            raise Park(f"{key} is already being prepared.")
        if held := source.size(prep):
            entry |= {"size": held, "label": True}
        else:
            try:
                answer = engine.tools.claude(sizing.prompt(source.get(prep)), sizing.MODEL, [])
                engine.store.note(name, prep, "spent", step="size", **{k: v for k, v in answer.items() if k != "result"})
                entry["size"], entry["why"] = sizing.parse(answer["result"])
            except STOPS as failed:  # you can still choose without a suggestion
                print(f"size: {failed}")
    waited(root, lambda: engine.store.write(SIZING, engine.store.read(SIZING) | {asked: entry}))


def repo_commands(cfg: dict[str, Any], run: Run) -> dict[str, Any]:
    """Read from the config now, so a command added after the run started still counts."""
    return cfg.get("repos", {}).get(run.repo, {}).get("commands", {})


def self_review(engine: Engine, run: Run) -> str:
    said = engine.review(run)
    engine.self_review(run)
    return said


def keep(engine: Engine, run: Run, text: str) -> str:
    """An answer joins the repo's standing decisions only when you say it's a rule. Most answers are for one run."""
    asked = lead.unsettled(engine, run)
    if not asked or not text.strip():
        raise ToolError(f"{run.key} has no question the lead agent left for you.")
    lead.remember(run, asked, text)
    engine.store.event(run, "decision_kept")
    return f"Kept as a standing decision for {run.repo}."


def show_status(engine: Engine, cfg: dict[str, Any], as_json: bool = False) -> None:
    runs = engine.store.all()
    held = engine.throttle.hold_new(len(running(engine))) or your_pile(engine, cfg)
    file = state_root() / "skipped.json"
    found = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    skipped = {ticket: reason for ticket, reason in found.items() if not engine.store.exists(*ticket.split("/", 1))}
    if as_json:
        print(json.dumps({"runs": [run_fields(run) for run in runs], "held": held, "skipped": skipped}, indent=2))
        return
    for run in runs:
        step = run.current["id"] if run.current else "-"
        print(f"{run.label:9} {run.repo}/{run.key} {step} {run.held or run.reason or run.pr}")
    if held:
        print(f"held     new tickets: {held}")
    for ticket, reason in skipped.items():
        print(f"skipped  {ticket} {reason}")


def show_needs_you(engine: Engine, as_json: bool = False) -> None:
    """The runs the board lists under Needs you: stopped ones, and ones waiting for you to finish them, such as a review for prefix+shift+u."""
    runs = [run for run in engine.store.all() if heading(run) == "Needs you" and not run.landed]
    if as_json:
        listed = [run_fields(run) | {"next": engine.next_action(run), "choices": engine.choices_data(run)} for run in runs]
        print(json.dumps({"runs": listed}, indent=2))
        return
    for run in runs:
        why = f"A draft PR waits for your self-review: {run.pr}" if engine.reviewable(run) else run.reason
        print(f"{run.label:9} {run.repo}/{run.key} {why}\n          {engine.next_action(run)}")


def show_list(cfg: dict[str, Any], as_json: bool) -> None:
    """What each repo has ready. As JSON, a source that fails shows its error and the others still show."""
    found: dict[str, dict[str, Any]] = {}
    for name, repo in cfg["repos"].items():
        if not as_json:
            print(name, *make_source(name, repo, cfg.get("jira", {})).ready())
            continue
        try:
            found[name] = {"ready": list(make_source(name, repo, cfg.get("jira", {})).ready()), "error": ""}
        except ToolError as failed:
            found[name] = {"ready": [], "error": str(failed)}
    if as_json:
        print(json.dumps({"repos": found}, indent=2))


def show_refresh(cfg: dict[str, Any], store: Store) -> None:
    snapshot = poll(cfg, store)
    for name, repo in snapshot["repos"].items():
        print(f"{name}: {repo['error'] or str(len(repo['items'])) + ' open'}")
    print(f"PRs: {snapshot['prs']['error'] or len(snapshot['prs']['items'])}")


def show_doctor(cfg: dict[str, Any], launch: bool, probe: bool) -> int:
    results = doctor(cfg, launch, state_root() / "runs", agent_token(cfg), probe)
    for r in results:
        said = r.note if r.ok else r.detail
        print(f"{'skip' if r.skipped else 'ok  ' if r.ok else 'FAIL'} {r.name}{': ' + said if said else ''}")
    return 0 if all(r.ok for r in results) else 1


ADVANCE_WAIT = 180  # seconds, longer than a tick takes, the lead agent's look included


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    via = os.environ.pop("WORKSHOP_VIA", "")  # popped, so nothing this run starts inherits it
    as_json = command in JSON_COMMANDS and "--json" in argv[1:]
    if as_json:
        argv = [argv[0], *(word for word in argv[1:] if word != "--json")]
    if command not in COMMANDS or len(argv) <= COMMANDS[command]:
        print(__doc__, file=sys.stderr)
        return 2
    if command in ("advance", "sample") and not config_path().exists():
        return 0  # herdr fires this for everyone who has the plugin, configured or not
    if "TMPDIR" not in os.environ and (folder := temp_folder()):
        Path(folder).expanduser().mkdir(parents=True, exist_ok=True)
        os.environ["TMPDIR"] = str(Path(folder).expanduser())
    if command == "finish" and not config_path().exists():
        return post_review(here())  # no runs here, so it's a plain PR review
    if not config_path().exists():
        print(f"workshop: no config at {config_path()}. Copy config.example.toml there.", file=sys.stderr)
        return 1
    try:
        cfg = config()
    except tomllib.TOMLDecodeError as bad:
        print(f"workshop: {config_path()} isn't valid TOML: {bad}", file=sys.stderr)
        return 1
    prefix = str(cfg.get("comment_prefix", PREFIX)).strip()
    if not prefix:
        # Without one, workshop's comments would read as yours and nothing could tell them apart.
        print(f"workshop: comment_prefix in {config_path()} can't be empty", file=sys.stderr)
        return 1
    if bad_budget(cfg):
        print(f"workshop: max_usd in {config_path()} must be a number, 0 or more", file=sys.stderr)
        return 1
    if bad_budget_stop(cfg):
        print(f"workshop: budget_stop in {config_path()} must be true or false", file=sys.stderr)
        return 1
    if bad := bad_commands(cfg) or bad_watch(cfg) or bad_liveness(cfg) or bad_queue(cfg):
        print(f"workshop: {config_path()}: {bad}", file=sys.stderr)
        return 1
    try:
        hours_of(cfg.get("throttle", {}))
        token = agent_token(cfg)
    except ValueError as bad:
        print(f"workshop: {config_path()}: {bad}", file=sys.stderr)
        return 1
    root = state_root()
    root.mkdir(parents=True, exist_ok=True)
    tools.AGENT_ALLOW[:] = cfg.get("agents", {}).get("allow", [])
    engine = Engine(Tools(token), Store(root), source_for(cfg), Throttle(usage_path(), cfg.get("throttle", {}), root=root), prefix=prefix, budget_for=budget_for(cfg), budget_stops=budget_stops_for(cfg), qa_minutes_for=qa_minutes_for(cfg), flaky_for=flaky_for(cfg), quiet_minutes=cfg.get("quiet_minutes", QUIET_MINUTES), prompt_minutes=cfg.get("prompt_minutes", PROMPT_MINUTES), quarantine_after=quarantine_after_for(cfg))
    try:
        match command:
            case "tick":
                timed_tick(engine, cfg, root)
            case "advance":
                locked(root, lambda: advance_all(engine), ADVANCE_WAIT)  # an agent's event comes once, so a busy tick mustn't drop it
            case "start":
                waited(root, lambda: print(engine.explain(begin(engine, cfg, argv[1], argv[2], "--override" in argv, "--restart" in argv))))
            case "status":
                show_status(engine, cfg, as_json)
            case "needs-you":
                show_needs_you(engine, as_json)
            case "explain":
                run = engine.store.find(argv[1])
                print(json.dumps(engine.facts(run), indent=2) if as_json else engine.explain(run))
            case "resume":
                waited(root, lambda: print(engine.explain(engine.resume(engine.store.find(argv[1]), person=True))))
            case "pr":
                mode = "claimed" if "--claimed" in argv else "silent" if "--silent" in argv else ""
                waited(root, lambda: print(engine.explain(begin_review(engine, cfg, argv[1], mode))))
            case "rerequest":
                waited(root, lambda: rerequest(engine, cfg, argv[1]))
            case "merge":
                waited(root, lambda: print(merge(engine, cfg, argv[1], argv[2] if len(argv) > 2 else "")))
            case "reply":
                waited(root, lambda: print(engine.explain(begin_reply(engine, cfg, argv[1]))))
            case "fix-ci":
                waited(root, lambda: print(engine.explain(begin_fix_ci(engine, cfg, argv[1]))))
            case "fix-conflict":
                waited(root, lambda: print(engine.explain(begin_fix_conflict(engine, cfg, argv[1]))))
            case "talk":
                engine.talk(engine.store.find(argv[1]))
            case "claim":
                waited(root, lambda: print(engine.explain(engine.claim(engine.store.find(argv[1])))))
            case "prepare":
                size = next((size for flag, size in SIZE_FLAGS.items() if flag in argv[2:]), "")
                waited(root, lambda: (run := begin_prepare(engine, cfg, argv[1], size)) and take_me_to(engine, run))
            case "size":
                size_ticket(engine, cfg, argv[1], root)
            case "sample":
                read_limits(engine)
                sample(root, engine.throttle.snapshot(), agents_open(), Meter())
                look_after(engine, cfg)
            case "sweep":
                if no_room(engine, cfg):
                    raise Park("Not now: every slot is busy, or the limits are holding new work.")
                waited(root, lambda: print(engine.explain(begin_sweep(engine, cfg, argv[1], argv[2]))))
            case "review":
                waited(root, lambda: print(self_review(engine, engine.store.find(argv[1]))))
            case "pr-context":
                run = engine.store.find(argv[1])
                print(engine.pr_context(run, repo_commands(cfg, run).get("ci_status", "")))
            case "follow-up":
                print(follow_up(engine, cfg, engine.store.find(argv[1]), argv[2]))
            case "ci":
                run = engine.store.find(argv[1])
                commands = repo_commands(cfg, run)
                waited(root, lambda: print(engine.run_ci(run, commands.get("ci_by_hand") or commands.get("ci", ""))))
            case "finish":
                return finish(engine, root, cfg)
            case "approve":
                if awaits_go(engine, run := engine.store.find(argv[1])):
                    return finish_reply(engine, run, run.worktree, root)  # a reply run has no gate: your go is the finish preview
                waited(root, lambda: print(engine.explain(engine.approve(engine.store.find(argv[1])))))
            case "reject":
                waited(root, lambda: print(engine.explain(engine.reject(engine.store.find(argv[1]), argv[2]))))
            case "answer":
                waited(root, lambda: print(engine.explain(engine.answer(engine.store.find(argv[1]), argv[2]))))
            case "merge-listed":
                waited(root, lambda: print(merge_listed(engine, cfg, engine.store.find(argv[1]))))
            case "merge-after":
                waited(root, lambda: print(merge_after(engine, engine.store.find(argv[1]), " ".join(argv[2:]))))
            case "keep":
                waited(root, lambda: print(keep(engine, engine.store.find(argv[1]), argv[2])))
            case "retry":
                waited(root, lambda: print(engine.explain(engine.retry(engine.store.find(argv[1]), " ".join(argv[2:]), accept_hooks=True, where="on the board" if via == "board" else "by retry"))))
            case "pass":
                waited(root, lambda: print(engine.explain(engine.accept(engine.store.find(argv[1]), " ".join(argv[2:])))))
            case "drop":
                waited(root, lambda: print(engine.explain(engine.drop(engine.store.find(argv[1]), " ".join(argv[2:])))))
            case "tidy":
                waited(root, lambda: print(engine.tidy(engine.store.find(argv[1]))))
            case "list":
                show_list(cfg, as_json)
            case "doctor":
                return show_doctor(cfg, "--no-launch" not in argv, "--probe" in argv)
            case "schedule":
                print(schedule(argv[1:]))
            case "stats":
                history = engine.store.history()
                print(json.dumps(stats_data(history, work_of(cfg)), indent=2) if as_json else stats(history, work_of(cfg)))
            case "refresh":
                read_limits(engine)
                warm_tickets(engine)
                locked(root, lambda: (advance_talks(engine), check_tickets(engine)))
                show_refresh(cfg, engine.store)
            case "board":
                show(engine, cfg)
            case "open-board":
                engine.tools.open_board()
            case "lead":
                engine.tools.open_lead(root / "lead", cfg.get("lead", {}).get("mcp", []), cfg.get("lead", {}).get("allow", []))
        return 0
    except (Park, PipelineError, ToolError, KeyError) as stop:
        print(f"workshop: {stop.args[0] if isinstance(stop, KeyError) and stop.args else stop}", file=sys.stderr)  # a KeyError quotes its message
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
