# Keep the assignment, as `python -OO` strips a docstring. See `test_usage_without_docstrings.py`.
__doc__ = """Usage: workshop tick | advance | start <repo> <key>... [--over-cap] [--restart] | needs-you [--json] | explain [--json] <[repo/]key> | resume <[repo/]key> | pr <url> [--claimed|--silent] | rerequest <url> | reply <url> | fix-ci <url> | fix-conflict <url> | talk <[repo/]key> | merge <url> [sha] [<url> [sha]]... | merge-listed <[repo/]key> | merge-cancel <url> | merge-after <[repo/]key> [order] | claim <[repo/]key> | review <[repo/]key> | pr-context <[repo/]key> | ci <[repo/]key> | follow-up <[repo/]key> <file> | sample | update | prepare <[repo/]key or idea> [--small|--medium|--large] [--low-risk|--medium-risk|--high-risk] | size <[repo/]key or idea> | cause <[repo/]key> [<cause>[, <cause>]...] | sweep <repo> <name> | finish | approve <[repo/]key> [places or an option] | send-to <[repo/]key> [<step>] "<note>" | answer <[repo/]key> <text> | keep <[repo/]key> <text> | answers | decisions [go|no <number>] | reconcile [apply|skip <number>] | follow-ups [--json] | follow-ups file|skip <number>... | retry <[repo/]key> [note] | rethink <[repo/]key> [note] | override <[repo/]key> [note] | drop <[repo/]key> [reason] | tidy <[repo/]key> | list [--json] | doctor [--no-launch] [--probe] | schedule [<every>|off] | reset-auto <repo> <source> | refresh | board | open-board | lead [--fresh [--now]] | session-token | label-check | acting-guard | hide-tokens | suite -- <command> | workstream on|off|open <[repo/]key> [<usd>] | help | events"""

import fcntl
import json
import os
import re
import subprocess
import sys
import termios
import time
import tomllib
import tty
from collections.abc import Callable
from functools import partial
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import acting, answers, autoapprove, causes, events, features, followups, gh_login, label_check, lead, outcomes, reconcile, risk, session_token, shell, sizing, spacing, stops, tools, updates, workstream_lead
from .backlog import SNAPSHOT, github_repo, poll
from .board import show
from .boardview import DONE_HOURS, LISTED, Standing, Work, heading, red_advice, red_merges
from .chat import CHAT, Chat
from .doctor import doctor, Result
from .engine_base import BASES, DATA_WAIT, DROPPED
from .engine import APPROVALS, ENVIRONMENTS, MANUAL, PREFIX, PROMPT_MINUTES, QUIET_MINUTES, STALL_MINUTES, STOPS, SWEEP_EVERY, SWEEPS, WATCH, Engine, Park
from .finishing import DECIDED, SHOWN_SECONDS, awaits_go, finish, finish_choices, finish_reply, finish_review, here, offer_reply, pick, post_review, refresh_soon, step_away
from .keep import WATCH_DAYS, Facts, cleared, comment_ids, decide, fresh, thread_of, waiting
from .checkouts import bad_setting, sync_checkouts  # noqa: F401  # patched here by tests
from .launch import (
    FOLLOW_UP_FIELDS,
    MOVED,
    PATIENCE,
    STARTED,
    STACK_DEPTH,
    WORK_ITEM_KEY,
    TITLE,
    acts_of,
    adrs_for,
    agent_token,
    auto_approve_for,
    bad_budget,
    bad_budget_stop,
    bad_commands,
    bad_lead,
    bad_liveness,
    bad_prose_skill,
    bad_queue,
    bad_repo_sources,
    bad_watch,
    begin,
    begin_fix_ci,
    begin_fix_conflict,
    begin_prepare,
    begin_reply,
    begin_review,
    begin_sweep,
    being_prepared,
    budget_for,
    budget_stops_for,
    chat_of,
    code_commit,
    config,
    config_path,
    find_work_item,
    flaky_for,
    follow_up,
    lead_token,
    locked,
    needs_labels_for,
    never_holds,
    no_room,
    overlap_waits_for,
    prepare_source,
    prose_skills,
    qa_minutes_for,
    quarantine_after_for,
    queue_held,
    read_limits,
    read_only_token,
    repo_of,
    review_settings,
    risk_for,
    save_skipped,
    set_room,
    source_for,
    stack_on,
    state_root,
    take_suggestion,
    waited,
)
from .launch import waited as take_turn
from .merging import cancel, merge, merge_listed
from .open_prs import shared
from .pipeline import PROSE_SKILLS, RISKS, PipelineError, load
from .publishers import publishers
from .remind import remind
from .review import needs_you
from .schedule import schedule
from .shell import ToolError, run, run_json
from .sources import CLAIMS, CiSource, MarkdownSource, PrepareSource, PullRequestSource, ReplySource, Source, SweepSource, failures, make_source, together
from .store import SIZING, Run, Store, UnknownFormat, read_state, run_fields
from .system import Meter, agents_open
from .throttle import Throttle, hours_of, usage_path
from .tick import APPROVALS_AFTER, WATCH_CALLS, Batch, Look, advance_all, advance_talks, ask_lead, check_approvals, check_chat, check_outcomes, check_work_items, consult_lead, end_watches, hear_comments, hold_thread, look_after, look_again, look_outcomes, name_check, rerequest, restack_all, start_ready, start_sweeps, tick, timed_tick, warm_work_items, warm_watched, watch_facts, watch_prs, watched_runs
from .tools import Tools, temp_folder
from .usage import sample
from .without_me import by_person, label_guard, off_list, start_check


# Commands here that print JSON on --json. Only these, and a feature command with `json=True`, take the flag out of argv: retry, pass and drop join the rest into a note, which the flag mustn't lose a word from.
JSON_COMMANDS = {"needs-you", "explain", "list", "follow-ups"}
WORDED_COMMANDS = {"note", "override", "answer", "retry", "rethink", "send-to"}
SIZE_FLAGS = {"--small": "S", "--medium": "M", "--large": "L"}
RISK_FLAGS = {f"--{level}-risk": level for level in RISKS}
# Each command and how many arguments it needs.
COMMANDS = {"tick": 0, "advance": 0, "start": 2, "needs-you": 0, "explain": 1, "resume": 1, "pr": 1, "reply": 1, "fix-ci": 1, "fix-conflict": 1, "talk": 1, "rerequest": 1, "merge": 1, "merge-listed": 1, "merge-cancel": 1, "merge-after": 1, "claim": 1, "review": 1, "pr-context": 1, "ci": 1, "follow-up": 2, "prepare": 1, "size": 1, "cause": 1, "sample": 0, "update": 0, "sweep": 2, "finish": 0, "approve": 1, "send-to": 2, "answer": 2, "keep": 2, "answers": 0, "decisions": 0, "reconcile": 0, "follow-ups": 0, "retry": 1, "rethink": 1, "override": 1, "drop": 1, "tidy": 1, "list": 0, "doctor": 0, "schedule": 0,"reset-auto": 2, "refresh": 0, "board": 0, "open-board": 0, "lead": 0, "session-token": 0, "label-check": 0, "acting-guard": 0, "workstream": 2, "help": 0, "events": 0}


def forms(usage: str) -> list[str]:
    """Each form in a usage line. A ` | ` inside square brackets splits none."""
    found, word = [], ""
    for part in usage.removeprefix("Usage: workshop ").split(" | "):
        word = f"{word} | {part}" if word else part
        if word.count("[") == word.count("]"):
            found.append(word)
            word = ""
    return found


def full_usage(added: dict[str, features.Command]) -> str:
    return " | ".join([__doc__, *(one.usage for one in added.values())])


def merge_asks(words: list[str]) -> list[tuple[str, str]]:
    """Each PR link with the sha after it, where a word that isn't a link follows."""
    asks: list[tuple[str, str]] = []
    for word in words:
        if asks and not word.startswith(("https://", "http://")):
            asks[-1] = (asks[-1][0], word)
        else:
            asks.append((word, ""))
    return asks


def each(root: Path, command: str, items: list[str], act: Callable[[str], None]) -> int:
    """Each item takes its own turn at the lock, so a command that asked meanwhile runs between them. One that fails is named, and the rest still run."""
    failed = 0
    for item in items:
        try:
            take_turn(root, lambda: act(item), f"{command} {item}")
        except (Park, PipelineError, ToolError, KeyError) as stop:
            print(f"workshop: {item}: {stop.args[0] if isinstance(stop, KeyError) and stop.args else stop}", file=sys.stderr)
            failed = 1
    return failed


def merge_after(engine: Engine, run: Run, order: str) -> str:
    """An order a design or a person sets, such as a merge that waits for a build. Workshop's own merge holds to it, but a merge on GitHub doesn't."""
    run.merge_after = order.strip()
    engine.store.event(run, "merge_order", order=run.merge_after)
    engine.save(run)
    return f"{run.key} merges only after: {run.merge_after}" if run.merge_after else f"{run.key} has no merge order now."


def take_me_to(engine: Engine, run: Run) -> None:
    """You asked for this talk, and it needs you now."""
    print(engine.explain(run))
    try:
        engine.tools.focus(run.pane)
    except STOPS:
        pass  # g on the board still goes there


def size_work_item(engine: Engine, cfg: dict[str, Any], asked: str, root: Path) -> None:
    """Saves what the board needs to ask a work item's size and risk, under the words it asked with. The model is only read for what no label says."""
    name, key = find_work_item(engine, cfg, asked)
    source, prep = prepare_source(cfg, name), f"prep-{key}"
    new = not source.stages(prep) and not source.in_queue(prep)  # past new, there's nothing to ask
    entry = {"ticket": f"{name}/{key}", "size": "", "why": "", "label": False, "risk": "", "risk_why": "", "risk_label": False, "ask": new}
    if new:
        if being_prepared(engine, name, key):
            raise Park(f"{key} is already being prepared.")
        reads = (("size", sizing, source.size, "why", "label"), ("risk", risk, source.risk, "risk_why", "risk_label"))
        for step, reader, held_of, why, labelled in reads:
            if held := held_of(prep):
                entry |= {step: held, labelled: True}
                continue
            try:
                answer = engine.tools.claude(reader.prompt(source.get(prep)), sizing.MODEL, [], tags={"repo": name, "ticket": key, "step": step})
                engine.store.note(name, prep, "spent", step=step, **{k: v for k, v in answer.items() if k != "result"})
                entry[step], entry[why] = reader.parse(answer["result"])
            except STOPS as failed:  # you can still choose without a suggestion
                print(f"{step}: {failed}")
    waited(root, lambda: engine.store.write(SIZING, engine.store.read(SIZING) | {asked: entry}), saving=True)


def suggest_cause(engine: Engine, root: Path, run: Run) -> str:
    """A cheap read of your latest note, to suggest why the work came back. With no suggestion you still choose."""
    files = engine.store.files(run)
    notes = [path for path in (files / "feedback.md", files / "rework-plan.md") if path.exists()]
    if not notes:
        raise ToolError(f"{run.key} has no note from you to read.")
    try:
        answer = engine.tools.claude(causes.prompt(max(notes, key=lambda path: path.stat().st_mtime).read_text(encoding="utf-8"), run.sent_back_by), sizing.MODEL, [], tags={"repo": run.repo, "ticket": run.key, "step": "cause"})
    except STOPS as failed:
        return f"No suggestion: {failed}"
    waited(root, lambda: engine.store.event(run, "spent", step="cause", **{k: v for k, v in answer.items() if k != "result"}), saving=True)
    if found := causes.parse(answer["result"]):
        return f"Suggested: {found}. Confirm with: workshop cause {run.key} \"{found}\""
    return "No suggestion."


def repo_commands(cfg: dict[str, Any], run: Run) -> dict[str, Any]:
    """Read from the config now, so a command added after the run started still counts."""
    return cfg.get("repos", {}).get(run.repo, {}).get("commands", {})


def your_review(engine: Engine, run: Run) -> str:
    said = engine.review(run)
    engine.your_review(run)
    return said


def keep(engine: Engine, run: Run, text: str) -> str:
    """An answer joins the repo's standing decisions only when you say it's a rule. Most answers are for one run."""
    asked = lead.unsettled(engine, run)
    if not asked or not text.strip():
        raise ToolError(f"{run.key} has no question the Operator left for you.")
    lead.remember(run, asked, text)
    engine.store.event(run, "decision_kept")
    return f"Kept as a standing decision for {run.repo}."


def show_needs_you(engine: Engine, cfg: dict[str, Any], as_json: bool = False) -> None:
    """The runs the board lists under Needs you, Merging by itself, On hold and Snoozed, as you asked for the full list: stopped ones, and ones waiting for you to finish them, such as a review for prefix+shift+u. A settled run is left out. Then each go on a merge that ended without you asking."""
    from .features import asks  # here, as `workshop update` loads no feature file

    standing = Standing.of(engine.store, engine.reviewable, time.time(), cfg.get("done_hours", DONE_HOURS))
    runs = [run for row in standing.rows if row.group in LISTED for run in row.people if heading(run) == "Needs you"]
    dropped, red = read_state(engine.store, DROPPED), red_merges(read_state(engine.store, BASES))
    if as_json:
        listed = [run_fields(run) | {"next": engine.next_action(run), "choices": engine.choices_data(run)} for run in runs]
        decisions = [one.entry() for one in asks.listing(engine, cfg)]
        print(json.dumps({"decisions": decisions, "runs": listed, "dropped_merges": [{"pr": url, "why": notice["why"]} for url, notice in dropped.items()], "red_bases": [{"pr": url, "why": red_advice(entry)} for url, entry in red.items()]}, indent=2))
        return
    for run in runs:
        why = f"A draft PR waits for your review: {run.pr}" if engine.reviewable(run) else run.reason
        print(f"{run.label:9} {run.repo}/{run.key} {why}\n          {engine.next_action(run)}")
    for url, notice in dropped.items():
        print(f"{'dropped':9} {url} {notice['why']}")
    for url, entry in red.items():
        print(f"{'red':9} {url} {red_advice(entry)}")
    if found := asks.listing(engine, cfg):
        print("\n".join(["Decisions:", *map(asks.text_of, found)]))


def show_list(cfg: dict[str, Any], as_json: bool) -> None:
    """What each repo has ready. As JSON, a source that fails shows its error and the others still show."""
    found: dict[str, dict[str, Any]] = {}
    for name, repo in cfg["repos"].items():
        if not as_json:
            source = make_source(name, repo, cfg.get("jira", {}))
            print(name, *source.ready())
            for prefix, why in failures(source).items():
                print(f"{name}/{prefix}: {why}", file=sys.stderr)
            continue
        try:
            source = make_source(name, repo, cfg.get("jira", {}))
            ready = list(source.ready())
            found[name] = {"ready": ready, "error": together(failures(source))}
        except ToolError as failed:
            found[name] = {"ready": [], "error": str(failed)}
    if as_json:
        print(json.dumps({"repos": found}, indent=2))


def show_refresh(cfg: dict[str, Any], store: Store) -> None:
    snapshot = poll(cfg, store)
    for name, repo in snapshot["repos"].items():
        print(f"{name}: {repo['error'] or str(len(repo['items'])) + ' open'}")
    print(f"PRs: {snapshot['prs']['error'] or len(snapshot['prs']['items'])}")
    try:
        shared(store.root, cfg)
    except STOPS as failed:
        print(f"Checks and clashes of open PRs: {failed}")


def show_doctor(cfg: dict[str, Any], launch: bool, probe: bool) -> int:
    def say(r: Result) -> None:
        said = r.note if r.ok else r.detail
        print(f"{'skip' if r.skipped else 'ok  ' if r.ok else 'FAIL'} {r.name}{': ' + said if said else ''}", flush=True)

    results = doctor(cfg, launch, state_root() / "runs", agent_token(cfg), probe, read_only_token(cfg), lead_token(cfg), say)
    return 0 if all(r.ok for r in results) else 1


def run_update(engine: Engine, root: Path) -> None:
    """Holds the lock from the first check to the end, and never waits for it: a tick that has it may start an agent."""
    if not locked(root, lambda: print(updates.update(engine.store, engine.tools))):
        raise ToolError(MOVED if code_commit() != STARTED else "Not updating: a tick or another command holds the lock. Try again in a moment.")


ADVANCE_WAIT = 180  # seconds, longer than a tick takes, the Operator's look included
NAMES_A_RUN = {"start", "resume", "pr", "rerequest", "merge", "merge-listed", "merge-after", "reply", "fix-ci", "fix-conflict", "claim", "review", "ci", "approve", "send-to", "cause", "answer", "keep", "retry", "rethink", "override", "drop", "tidy", "sweep"}  # their first word is a work item or a PR, never text a person wrote


def main(argv: list[str]) -> int:
    path = gh_login.past(os.environ.get("PATH", os.defpath))  # workshop labels work items itself: features/without_me.md
    os.environ["PATH"] = f"{gh_login.BIN}{os.pathsep}{path}" if gh_login.ours(os.environ) else path  # run by an agent, it acts with the token of that agent
    if refused := acting.refusal(argv):  # here alone: what a command runs inside itself was checked with it
        print(refused, file=sys.stderr)
        return 2
    after: list[Callable[[int], None]] = []
    code = 1
    try:
        code = dispatch(argv, after)
        return code
    finally:
        for record in after:
            record(code)


def dispatch(argv: list[str], after: list[Callable[[int], None]] | None = None, still: Callable[[], None] = lambda: None, decided: bool = False) -> int:
    """One command. `after` takes what to run with its exit code. A command run by another gets none, so an answer is logged once.

    `still` runs under the lock, before the command acts, and raises to stop it. `merge` skips it, as it names its commit. A command that answers a stop also checks there that its run is still at it: features/asks.md. `decided` is for one `decide` sends, which holds what the person said.
    """
    command = argv[0] if argv else ""
    via = os.environ.pop("WORKSHOP_VIA", "")  # popped, so nothing this run starts inherits it
    expected = os.environ.pop(tools.STOP_ENV, None)
    if argv[1:2] in (["--help"], ["-h"]):  # ahead of everything a command does, the hooks and the config included
        try:
            added = features.gather("COMMANDS", COMMANDS, "__main__.py") if command != "update" else {}
        except ToolError as broken:
            print(f"workshop: {broken}", file=sys.stderr)
            return 1
        if own := [form for form in forms(full_usage(added)) if form.split()[0] == command]:
            print("Usage: workshop " + " | ".join(own))
            return 0
    if command == "reject" or command == "retry" and any(re.fullmatch(r"--to(=\S*)?", word) for word in argv):
        key, *_ = [*(word for at, word in enumerate(argv[1:], 1) if not word.startswith("--to") and argv[at - 1] != "--to"), "<[repo/]key>"]
        print(f"workshop: nothing was sent. Run `workshop send-to {key} <step> \"<note>\"` to move a run to a step, or `workshop send-to {key} \"<note>\"` for a gate with no step to go to.", file=sys.stderr)
        if command == "reject" and acting.in_lead_tab(state_root()):  # an old click: features/without_me.md
            from .features.question_guard import to_the_box  # here, as `workshop update` loads no feature file

            print(f"At a gate, a click for this command doesn't count. {to_the_box(key if '/' in key else f'<repo>/{key}')}", file=sys.stderr)
        return 2
    if argv == ["acting-guard", "lead"]:
        try:
            refusal = label_guard(sys.stdin.read(), config())
        except Exception as failed:  # only exit 2 stops a command
            refusal = f"Refused: the guard can't read this call or the config ({failed})."
        print(refusal, end="\n" if refusal else "", file=sys.stderr)
        return 2 if refusal else 0
    if command == "acting-guard" and argv[1:]:
        return spacing.main(argv[1])
    if command == "acting-guard":
        try:
            allow = config().get("agents", {}).get("allow", [])
        except (OSError, ValueError, AttributeError):
            allow = []  # a broken config must not lift the guard
        tools.AGENT_ALLOW[:] = allow if isinstance(allow, list) else []
        return session_token.guard_main(state_root())
    if command == "label-check":
        try:
            label_check.set_up(sys.stdin.read(), os.environ)
        except (OSError, ValueError, AttributeError) as failed:
            print(f"workshop label-check: {failed}", file=sys.stderr)
        return 0  # with no proof, the guard on the text stays whole
    if command == "session-token":
        try:
            build = config().get("github", {}).get(gh_login.FILE_KEYS[0], "")
        except Exception as failed:
            print(f"workshop session-token: {failed}", file=sys.stderr)
            build = ""  # the hook still has to run, as every other record needs no config
        return session_token.main(state_root(), build, "")
    scans = command != "update"  # docs/reference/commands.md
    try:
        added = features.gather("COMMANDS", COMMANDS, "__main__.py") if scans else {}
        if scans:
            features.gather("EVENTS", events.EVENTS, "events.py")
    except ToolError as broken:
        print(f"workshop: {broken}", file=sys.stderr)
        return 1
    feature = added.get(command)
    as_json = "--json" in argv[1:] and (feature.json if feature else command in JSON_COMMANDS)
    if as_json:
        argv = [argv[0], *(word for word in argv[1:] if word != "--json")]
    needs = COMMANDS | {name: one.needs for name, one in added.items()}
    usage = full_usage(added)
    if command not in needs or len(argv) <= needs[command]:
        print(usage, file=sys.stderr)
        return 2
    if command == "help":
        print(usage)
        return 0
    if command == "events":
        print(events.render(), end="")
        return 0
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
    if not isinstance(cfg.get("herdr_socket", ""), str):
        print(f"workshop: herdr_socket in {config_path()} must be a path", file=sys.stderr)
        return 1
    shell.SOCKET = cfg.get("herdr_socket", "")
    if bad_budget(cfg):
        print(f"workshop: max_usd in {config_path()} must be a number, 0 or more", file=sys.stderr)
        return 1
    if bad_budget_stop(cfg):
        print(f"workshop: budget_stop in {config_path()} must be true or false", file=sys.stderr)
        return 1
    if bad_prose_skill(cfg):
        print(f"workshop: prose_skill in {config_path()} must be a skill name, like say-less:prose", file=sys.stderr)
        return 1
    PROSE_SKILLS.update({name: value.strip() for name, value in prose_skills(cfg).items()})
    if bad_setting(cfg):
        print(f"workshop: update_checkouts in {config_path()} must be true or false", file=sys.stderr)
        return 1
    if bad := bad_commands(cfg) or bad_watch(cfg) or bad_liveness(cfg) or bad_queue(cfg) or bad_lead(cfg) or bad_repo_sources(cfg):
        print(f"workshop: {config_path()}: {bad}", file=sys.stderr)
        return 1
    try:
        hours_of(cfg.get("throttle", {}))
        token, read, lead_held = agent_token(cfg), read_only_token(cfg), lead_token(cfg)
    except ValueError as bad:
        print(f"workshop: {config_path()}: {bad}", file=sys.stderr)
        return 1
    try:
        bad = features.bad_settings(cfg) if scans else ""
    except ToolError as broken:
        if command != "doctor":  # doctor names it among its results
            print(f"workshop: {broken}", file=sys.stderr)
            return 1
        bad = ""
    if bad:
        print(f"workshop: {config_path()}: {bad}", file=sys.stderr)
        return 1
    root = state_root()
    root.mkdir(parents=True, exist_ok=True)
    if scans:
        from .features import github_limit  # here, as `workshop update` loads no feature file

        github_limit.start(root, via, command)
    named = feature.names_run if feature else command in NAMES_A_RUN
    what = f"{command} {argv[1]}" if named and len(argv) > 1 else command

    def waited(root: Path, work: Callable[[], None]) -> None:
        take_turn(root, lambda: (engine.store.all(), still(), unmoved(), work()), what=what)  # one run file in an unknown format stops it: docs/reference/run-files.md

    def unmoved() -> None:
        if expected is None or engine.stop_mark(argv[1]) == expected:
            return
        if after:
            after.clear()  # a refused command answered nothing, so nothing is logged
        try:
            fitting(command)
        except stops.Refused as refused:
            raise stops.Refused(f"{argv[1]} {stops.MOVED} {refused.args[0]}") from None
        raise stops.Refused(f"{argv[1]} {stops.MOVED}")

    tools.AGENT_ALLOW[:] = cfg.get("agents", {}).get("allow", [])
    tools.BASES[:] = [repo.get("base", "main") for repo in cfg.get("repos", {}).values()]
    engine = Engine(
        Tools(token, read, lead_held),
        Store(root),
        source_for(cfg),
        Throttle(usage_path(), cfg.get("throttle", {}), root=root),
        prefix=prefix,
        budget_for=budget_for(cfg),
        risk_for=risk_for(cfg),
        needs_labels_for=needs_labels_for(cfg),
        budget_stops=budget_stops_for(cfg),
        qa_minutes_for=qa_minutes_for(cfg),
        flaky_for=flaky_for(cfg),
        overlap_waits_for=overlap_waits_for(cfg),
        never_holds_for=lambda run: never_holds(cfg, run.repo),
        quiet_minutes=cfg.get("quiet_minutes", QUIET_MINUTES),
        prompt_minutes=cfg.get("prompt_minutes", PROMPT_MINUTES),
        stall_minutes=cfg.get("stall_minutes", STALL_MINUTES),
        quarantine_after=quarantine_after_for(cfg),
        keeps_adrs=adrs_for(cfg),
        publishers=publishers(cfg)[0],
        auto_approve_for=auto_approve_for(cfg),
        off_list_for=lambda run, keys: off_list(engine, cfg, run.repo, keys, it=run.key.removeprefix("prep-")),
        note_rounds=cfg.get("design_note", {}).get("rounds", 2) if scans else 2,
    )
    engine.acts = acts_of(cfg)
    engine.person = by_person(command, via, os.environ)
    set_room(engine, cfg)
    engine.via, engine.environ, engine.expected = via, os.environ, expected
    engine.principal = command in WORDED_COMMANDS and not engine.person and not decided and acting.sent_by_principal(root)

    def again(*args: str, still: Callable[[], None] = still) -> int:
        if via:
            os.environ["WORKSHOP_VIA"] = via
        return dispatch(list(args), still=still, decided=engine.deciding)

    engine.dispatch = again

    def settle(run: Run, sent: str, words: str, act: Callable[[Run], Run]) -> Run:
        from .features import question_guard  # here, as `workshop update` loads no feature file

        return question_guard.settle(engine, cfg, run, sent, words, act)

    def fitting(sent: str, said: str = "") -> Run:
        """The run as it stands once the command holds the lock, where its stop takes this command."""
        run = engine.store.find(argv[1])
        allowed(run, lambda: stops.check(engine, run, sent, said=said))
        return run

    def allowed(run: Run, read: Callable[[], Any]) -> Any:
        """What `read` gives. Where it refuses, the Principal also hears how to get a click."""
        from .features import question_guard  # here, as `workshop update` loads no feature file

        try:
            return read()
        except stops.Refused as refused:
            if question_guard.needs_click(engine, run):
                raise stops.Refused(f"{refused.args[0]} {question_guard.to_the_box(f'{run.repo}/{run.key}')}") from None
            raise

    try:
        if expected is None and (command in stops.HOLDS_ITS_STOP or command == "drop" and via == "board"):  # a board left open over an update sends none
            expected = engine.stop_mark(argv[1])
        if scans and after is not None:
            from .features import asks  # here, as `workshop update` loads no feature file

            if command in asks.ANSWERING and (record := asks.watch(engine, cfg, Store(root), argv, via)):
                after.append(record)
        match command:
            case "tick":
                timed_tick(engine, cfg, root)
            case "advance":
                locked(root, lambda: advance_all(engine), ADVANCE_WAIT, "advance")  # an agent's event comes once, so a busy tick mustn't drop it
            case "start":
                return each(root, "start", [word for word in argv[2:] if not word.startswith("--")], lambda key: (engine.store.all(), start_check(engine, cfg, argv[1], key), print(engine.explain(begin(engine, cfg, argv[1], key, "--over-cap" in argv, "--restart" in argv)))))
            case "needs-you":
                show_needs_you(engine, cfg, as_json)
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
                shas = dict(merge_asks(argv[1:]))
                return each(root, "merge", list(shas), lambda url: (engine.store.all(), engine.log_go(url), print(merge(engine, cfg, url, shas[url]))))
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
                level = next((level for flag, level in RISK_FLAGS.items() if flag in argv[2:]), "")
                waited(root, lambda: (run := begin_prepare(engine, cfg, argv[1], size, level)) and take_me_to(engine, run))
            case "size":
                size_work_item(engine, cfg, argv[1], root)
            case "cause":
                run = engine.store.find(argv[1])
                if len(argv) > 2:
                    waited(root, lambda: engine.cause(run, " ".join(argv[2:])))
                else:
                    print(suggest_cause(engine, root, run))
            case "sample":
                read_limits(engine)
                sample(root, engine.throttle.snapshot(), agents_open(), Meter())
                look_after(engine, cfg)
                updates.look(engine.store)
            case "update":
                run_update(engine, root)
            case "sweep":
                if no_room(engine, cfg):
                    raise Park("Not now: every slot is busy, or the limits are holding new work.")
                waited(root, lambda: print(engine.explain(begin_sweep(engine, cfg, argv[1], argv[2]))))
            case "review":
                waited(root, lambda: print(your_review(engine, engine.store.find(argv[1]))))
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
                from .features import gate_pick  # here, so a feature that won't import stops no other command

                def approve() -> None:
                    run = fitting("approve")
                    words = allowed(run, lambda: stops.agreed(engine, run, " ".join(argv[2:])))
                    print(engine.explain(settle(run, "approve", words, engine.wait_on_data if words == DATA_WAIT else lambda run: gate_pick.approve(engine, cfg, run, words))))

                waited(root, approve)
            case "send-to":
                def send_to() -> None:
                    run = fitting("send-to")
                    to, note = allowed(run, lambda: stops.change(engine, run, argv[2], " ".join(argv[3:])))
                    print(engine.explain(settle(run, f"send-to {to}".strip(), note, lambda run: engine.send_to(run, to, note, accept_hooks=engine.person) if to else engine.reject(run, note))))

                waited(root, send_to)
            case "answer":
                waited(root, lambda: print(engine.explain(engine.answer(fitting("answer", argv[2]), argv[2], where="on the board" if via == "board" else "with workshop answer"))))
            case "merge-listed":
                waited(root, lambda: print(merge_listed(engine, cfg, engine.store.find(argv[1]))))
            case "merge-cancel":
                waited(root, lambda: print(cancel(engine, cfg, argv[1])))
            case "merge-after":
                waited(root, lambda: print(merge_after(engine, engine.store.find(argv[1]), " ".join(argv[2:]))))
            case "keep":
                waited(root, lambda: print(keep(engine, engine.store.find(argv[1]), argv[2])))
            case "answers":
                print(answers.listing(engine.store))
            case "decisions":
                if len(argv) == 1:
                    print(lead.cards(engine))
                else:
                    waited(root, lambda: print(lead.decide(engine, argv[1], argv[2] if len(argv) > 2 else "")))
            case "reconcile":
                if len(argv) == 1:
                    print(reconcile.cards(engine))
                else:
                    waited(root, lambda: print(reconcile.decide(engine, cfg, argv[1], argv[2] if len(argv) > 2 else "")))
            case "follow-ups":
                if len(argv) == 1:
                    print(followups.show(engine, as_json))
                else:
                    waited(root, lambda: print(followups.decide(engine, cfg, argv[1], argv[2:])))
            case "retry":
                waited(root, lambda: print(engine.explain(engine.retry(fitting("retry"), " ".join(argv[2:]), accept_hooks=engine.person, where="on the board" if via == "board" else "by retry"))))
            case "rethink":
                waited(root, lambda: print(engine.explain(engine.rethink(engine.store.find(argv[1]), " ".join(argv[2:])))))
            case "override":
                waited(root, lambda: print(engine.explain(engine.accept(fitting("override"), " ".join(argv[2:])))))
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
            case "reset-auto":
                print(autoapprove.reset(engine.store, cfg, argv[1], argv[2]))
            case "refresh":
                read_limits(engine)
                warm_work_items(engine)
                locked(root, lambda: (advance_talks(engine), check_work_items(engine)))
                show_refresh(cfg, engine.store)
            case "board":
                show(engine, cfg)
            case "open-board":
                engine.tools.open_board()
            case "workstream":
                if argv[1] not in ("on", "off", "open") or len(argv) > 4:
                    print(usage, file=sys.stderr)
                    return 2
                try:
                    cap = float(argv[3]) if len(argv) > 3 else None
                except ValueError:
                    raise ToolError(f"The cap must be a number over 0, not {argv[3]}.") from None
                waited(root, lambda: print(workstream_lead.open_session(engine, cfg, argv[2]) if argv[1] == "open" else workstream_lead.switch(engine, cfg, argv[2], argv[1] == "on", cap)))
            case "lead":
                from .features import lead_wait  # here, so a feature that won't import stops no other command

                if sorted(argv[1:]) not in ([], ["--fresh"], ["--fresh", "--now"]):
                    print(usage, file=sys.stderr)
                    return 2
                if argv[1:] == ["--fresh"] and (why := lead_wait.keep_chat(engine, root / "lead")):
                    raise ToolError(f"The Principal stays open, as {why}. Where the person asks for a restart anyway, run `workshop lead --fresh --now`.")
                engine.tools.open_lead(root / "lead", cfg.get("lead", {}).get("mcp", []), cfg.get("lead", {}).get("allow", []), cfg.get("lead", {}).get("name", tools.LEAD_TAB), prefix if "tickets" in acts_of(cfg) else "", fresh="--fresh" in argv, remote_control=cfg.get("lead", {}).get("remote_control", False))
            case _:
                return added[command].run(engine, cfg, [*argv, "--json"] if as_json else argv, partial(waited, root)) or 0
        return 0
    except (Park, PipelineError, ToolError, KeyError) as stop:
        print(f"workshop: {stop.args[0] if isinstance(stop, KeyError) and stop.args else stop}", file=sys.stderr)  # a KeyError quotes its message
        if command == "board" and isinstance(stop, UnknownFormat):  # herdr closes the pane, and this text, with the process
            print("Press any key to close this.", file=sys.stderr)
            pick()
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
