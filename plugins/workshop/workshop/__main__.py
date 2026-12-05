"""Usage: workshop tick | advance | start <repo> <key> [--override] [--restart] | status [--json] | needs-you | explain <[repo/]key> | resume <[repo/]key> | pr <url> [--claimed|--silent] | reply <url> | fix-ci <url> | fix-conflict <url> | talk <[repo/]key> | merge <url> | merge-listed <[repo/]key> | merge-after <[repo/]key> [order] | claim <[repo/]key> | review <[repo/]key> | pr-context <[repo/]key> | ci <[repo/]key> | follow-up <[repo/]key> <file> | sample | prepare <[repo/]key or idea> [--small|--medium|--large] | size <[repo/]key or idea> | sweep <repo> <name> | finish | approve <[repo/]key> | reject <[repo/]key> <note> | answer <[repo/]key> <text> | keep <[repo/]key> <text> | retry <[repo/]key> [note] | pass <[repo/]key> [note] | drop <[repo/]key> [reason] | list | doctor [--no-launch] | schedule [<every>|off] | stats | refresh | board | open-board | lead"""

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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .backlog import SNAPSHOT, github_repo, poll
from . import lead, outcomes, sizing, tools
from .board import show
from .boardview import Work, full_pile, waiting
from .chat import CHAT, Chat
from .doctor import doctor
from .engine import APPROVALS, ENVIRONMENTS, MANUAL, PREFIX, STOPS, ci_state, SWEEP_EVERY, SWEEPS, WATCH, Engine, Park
from .keep import WATCH_DAYS, Facts, cleared, comment_ids, decide, fresh, thread_of, waiting
from .pipeline import PipelineError, load
from .remind import remind
from .review import needs_you
from .schedule import schedule
from .shell import ToolError, run, run_json
from .sources import CLAIMS, CiSource, MarkdownSource, PrepareSource, PullRequestSource, ReplySource, Source, SweepSource, make_source
from .stats import stats
from .store import SIZING, Run, Store
from .throttle import Throttle, hours_of, usage_path
from .system import Meter, agents_open
from .tools import Tools, temp_folder
from .usage import sample


PATIENCE = 15 * 60  # seconds a person's command waits its turn, as what you ask for no later tick picks up
DECIDED = {"APPROVED": "Approved.", "CHANGES_REQUESTED": "Changes requested, see the PR.", "COMMENTED": "Commented, see the PR."}
TICKET_KEY = re.compile(r"\d+|[A-Z][A-Z0-9]*-\d+")
TITLE = 72
STACK_DEPTH = 5  # layers at most: more needs a new plan, not another layer
SIZE_FLAGS = {"--small": "S", "--medium": "M", "--large": "L"}
# Each command and how many arguments it needs.
COMMANDS = {"tick": 0, "advance": 0, "start": 2, "status": 0, "needs-you": 0, "explain": 1, "resume": 1, "pr": 1, "reply": 1, "fix-ci": 1, "fix-conflict": 1, "talk": 1, "rerequest": 1, "merge": 1, "merge-listed": 1, "merge-after": 1, "claim": 1, "review": 1, "pr-context": 1, "ci": 1, "follow-up": 2, "prepare": 1, "size": 1, "sample": 0, "sweep": 2, "finish": 0, "approve": 1, "reject": 2, "answer": 2, "keep": 2, "retry": 1, "pass": 1, "drop": 1, "list": 0, "doctor": 0, "schedule": 0, "stats": 0, "refresh": 0, "board": 0, "open-board": 0, "lead": 0}


SHOWN_SECONDS = 1  # long enough to see it worked, with nothing to dismiss


def config_path() -> Path:
    return Path(os.environ.get("WORKSHOP_CONFIG", "~/.config/workshop/config.toml")).expanduser()


def config() -> dict[str, Any]:
    return tomllib.loads(config_path().read_text(encoding="utf-8"))


def state_root() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME", "~/.local/state")).expanduser() / "workshop"


def review_settings(cfg: dict[str, Any], repo: dict[str, Any]) -> dict[str, str]:
    """Yours, and a repo's can differ. The defaults assume nothing about how a team claims reviews."""
    found = {"mode": "silent", "claim": "none", "after_post": "none", "block_failing_ci": False, "copilot": False} | cfg.get("review", {}) | repo.get("review", {})
    if found["mode"] not in ("silent", "claimed") or found["claim"] not in CLAIMS or found["after_post"] not in ("none", "chat-reply"):
        raise KeyError(f"[review] takes mode silent or claimed, claim {', '.join(CLAIMS)}, and after_post none or chat-reply")
    if "chat" in (found["claim"].split("-")[0], found["after_post"].split("-")[0]) and "chat" not in cfg:
        raise KeyError("a chat claim or reply needs a [chat] table")
    return found


def agent_token(cfg: dict[str, Any]) -> str:
    """The token agents get as GH_TOKEN, or "" with none set. One that's set and can't be read raises, as agents would quietly get your login instead."""
    github = cfg.get("github", {})
    if not isinstance(github, dict):
        raise ValueError("github must be a table")
    if "agent_token_file" not in github:
        return ""
    named = github["agent_token_file"]
    if not isinstance(named, str) or not (path := Path(named).expanduser()).is_absolute():
        raise ValueError("github.agent_token_file must be a full path, or one from ~")
    try:
        found = path.read_text(encoding="utf-8").split()
    except UnicodeError:
        raise ValueError(f"github.agent_token_file: {path} isn't text") from None
    except OSError as failed:
        raise ValueError(f"github.agent_token_file: can't read {path}: {failed.strerror}") from None
    if len(found) != 1:
        raise ValueError(f"github.agent_token_file: {path} must hold one token and nothing else")
    return found[0]


def chat_of(cfg: dict[str, Any]) -> Chat | None:
    return Chat(cfg["chat"], Store(state_root()), Tools(agent_token(cfg)).claude) if "chat" in cfg else None


def source_for(cfg: dict[str, Any]) -> Callable[[Run], Source]:
    def find(run: Run) -> Source:
        repo = cfg["repos"][run.repo]
        path = Path(repo["path"]).expanduser()
        if run.preparing:
            return PrepareSource(make_source(run.repo, repo, cfg.get("jira", {})), cfg.get("backlog", {}))
        if run.sweeping:
            declined = Store(state_root()).read(SWEEPS).get(f"{run.repo}/{run.sweeping}", {}).get("declined", [])
            return SweepSource(make_source(run.repo, repo, cfg.get("jira", {})), run.sweeping, declined)
        if run.replying:
            return ReplySource(path, repo.get("bots", []))
        if run.fixing:
            return CiSource(path)
        return PullRequestSource(path, review_settings(cfg, repo)["claim"], chat_of(cfg)) if run.reviewing else make_source(run.repo, repo, cfg.get("jira", {}))

    return find


FOLLOW_UP_FIELDS = ("parent", "size", "labels")


def follow_up(engine: Engine, cfg: dict[str, Any], run: Run, path: str) -> str:
    """Work the person leaves out of this run, filed like its ticket but not prepared or queued. Workshop holds the Jira token, so an agent files it without seeing the token."""
    title, _, body = Path(path).read_text(encoding="utf-8").strip().partition("\n")
    if not (title := title.lstrip("# ").strip()):
        raise KeyError(f"{path} needs the title on its first line")
    lines, fields = body.strip().split("\n"), {}
    while lines and (name := lines[0].partition(":")[0].strip().lower()) in FOLLOW_UP_FIELDS:
        fields[name] = lines.pop(0).partition(":")[2].strip()
    if "labels" in fields:
        fields["labels"] = [label.strip() for label in fields["labels"].split(",") if label.strip()]
    source = PrepareSource(make_source(run.repo, cfg["repos"][run.repo], cfg.get("jira", {})), cfg.get("backlog", {}))
    key = source.hand_on_new(run.key, "", title, "\n".join(lines).strip(), **fields)
    engine.store.event(run, "follow_up_filed", ticket=key)
    return key


def budget_for(cfg: dict[str, Any]) -> Callable[[Run], float]:
    """A repo's max_usd beats the top level's, and 0 turns it off. A run whose repo has left the config has none."""

    def find(run: Run) -> float:
        repo = cfg.get("repos", {}).get(run.repo)
        return 0 if repo is None else repo.get("max_usd", cfg.get("max_usd", 0))

    return find


def bad_budget(cfg: dict[str, Any]) -> bool:
    """Checked at startup, as a wrong type would only fail once a step ends, outside what stops a run cleanly."""
    found = [table["max_usd"] for table in (cfg, *cfg.get("repos", {}).values()) if "max_usd" in table]
    return any(isinstance(value, bool) or not isinstance(value, (int, float)) or not value >= 0 for value in found)


def qa_minutes_for(cfg: dict[str, Any]) -> Callable[[Run], int]:
    """The repo's own time limit for qa, or 0 to keep the step's."""
    return lambda run: cfg.get("repos", {}).get(run.repo, {}).get("qa_minutes", 0)


def flaky_for(cfg: dict[str, Any]) -> Callable[[Run], list[str]]:
    """The names of the repo's checks that get one rerun when they fail."""
    return lambda run: cfg.get("repos", {}).get(run.repo, {}).get("flaky_checks", [])


def bad_commands(cfg: dict[str, Any]) -> str:
    """What's wrong with a repo's commands, qa_minutes or flaky_checks, if anything. Checked at startup, as it would otherwise only fail once a run reaches it."""
    for name, repo in cfg.get("repos", {}).items():
        minutes = repo.get("qa_minutes", 1)
        if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 1:
            return f"repos.{name}.qa_minutes must be a whole number, 1 or more"
        flaky = repo.get("flaky_checks", [])
        if not isinstance(flaky, list) or not all(isinstance(one, str) and one.strip() for one in flaky):
            return f"repos.{name}.flaky_checks must be a list of check names, none of them empty"
        commands = repo.get("commands", {})
        if not isinstance(commands, dict):
            return f"repos.{name}.commands must be a table"
        for step, command in commands.items():
            single = step in ("ci", "ci_by_hand", "ci_status")
            steps = command if isinstance(command, list) and not single else [command]
            if not steps or not all(isinstance(one, str) and one.strip() for one in steps):
                return f"repos.{name}.commands.{step} must be a command" + ("" if single else " or a list of commands") + ", none of them empty"
    return ""


def bad_watch(cfg: dict[str, Any]) -> str:
    for name, repo in cfg.get("repos", {}).items():
        if not isinstance(repo.get("watch", False), bool):
            return f"repos.{name}.watch must be true or false"
        days = repo.get("watch_days", WATCH_DAYS)
        if isinstance(days, bool) or not isinstance(days, int) or days < 1:
            return f"repos.{name}.watch_days must be a whole number, 1 or more"
        bots = repo.get("bots", [])
        if not isinstance(bots, list) or not all(isinstance(bot, str) for bot in bots):
            return f"repos.{name}.bots must be a list of logins"
    return ""


def begin(engine: Engine, cfg: dict[str, Any], name: str, key: str, override: bool = False, restart: bool = False, below: Run | None = None) -> Run:
    repo = cfg["repos"][name]
    source = make_source(name, repo, cfg.get("jira", {}))
    path = Path(repo["path"]).expanduser()
    pipeline = load(repo.get("pipeline", "ticket"), path, name)
    if not review_settings(cfg, repo)["copilot"]:  # a repo without Copilot would wait for a review that never comes
        pipeline["steps"] = [step for step in pipeline["steps"] if step["kind"] != "copilot"]
    base = below.branch if below else repo.get("base", "main")
    return engine.start(name, key, path, base, pipeline, source, override, restart, repo.get("commands"), environments=repo.get("environments"), below=below.key if below else "")


def repo_of(cfg: dict[str, Any], url: str) -> tuple[str, str]:
    """The configured repo and number of a PR. Matched on origin, because a repo's table can have any name."""
    found = re.fullmatch(r"https://[^/]+/([^/]+)/([^/]+)/pull/(\d+)/?", url)
    if found is None:
        raise KeyError(f"not a PR link: {url}")
    for name, repo in cfg["repos"].items():
        path = Path(repo["path"]).expanduser()
        if github_repo(path) == f"{found[1]}/{found[2]}":
            return name, found[3]
    raise KeyError(f"{found[1]}/{found[2]} needs a [repos] table with its path before workshop can review its PRs")


def merge(engine: Engine, cfg: dict[str, Any], url: str) -> str:
    """With admin override where the repo's table says merge = "admin", so you can merge alone. GitHub records who."""
    admin = cfg["repos"][repo_of(cfg, url)[0]].get("merge") == "admin"
    if not admin and engine.tools.pr_state(url)["reviewDecision"] != "APPROVED":
        raise ToolError(f'{url} isn\'t approved. merge = "admin" in its repo\'s table merges it without.')
    # Admin override skips GitHub's own rules, so these stand in for them.
    if (state := ci_state(engine.tools.checks(url)[1])) in ("failed", "pending"):
        raise ToolError(f"{url} has checks {state}. Merge once they pass.")
    if below := next((r.below for r in engine.store.all() if r.pr == url and r.below), ""):
        raise ToolError(f"{url} sits on the PR for {below}. Merge that one first.")
    if order := next((r for r in engine.store.all() if r.pr == url and r.merge_after), None):
        raise ToolError(f"{order.key} merges only after: {order.merge_after} Once that's true, clear it with workshop merge-after {order.repo}/{order.key}.")
    if threads := engine.tools.open_threads(url):
        raise ToolError(f"{url} has {threads} open thread{'s' * (threads > 1)}. Resolve them first.")
    engine.tools.merge(url, admin)
    if run := next((r for r in engine.store.all() if r.pr == url and r.status == "done" and not r.landed), None):
        engine.land(run)  # at once, rather than at the next tick
    return f"Merged {url}" + (" with admin override." if admin else ".")


def merge_after(engine: Engine, run: Run, order: str) -> str:
    """An order a design or a person sets, such as a merge that waits for a build. Workshop's own merge holds to it, but a merge on GitHub doesn't."""
    run.merge_after = order.strip()
    engine.store.event(run, "merge_order", order=run.merge_after)
    engine.save(run)
    return f"{run.key} merges only after: {run.merge_after}" if run.merge_after else f"{run.key} has no merge order now."


APPROVALS_AFTER = 60  # seconds after a push before comparing, as GitHub takes a moment to dismiss an approval
MERGES = "merges.md"  # the PRs a run wants approved and merged, one link per line


def merge_listed(engine: Engine, cfg: dict[str, Any], run: Run) -> str:
    """The PRs a run listed, approved and merged on your go. The agent never does it, so auto mode has nothing to refuse."""
    path = engine.store.files(run) / MERGES
    urls = re.findall(r"https://github\.com/[^\s/]+/[^\s/]+/pull/\d+", path.read_text(encoding="utf-8")) if path.exists() else []
    if not urls:
        raise ToolError(f"{run.key} lists no PRs to merge.")
    done, failed = [], []
    for url in urls:
        try:
            if engine.tools.pr_state(url)["state"] != "MERGED":
                engine.tools.approve(url, f"{engine.mark}Approved for {run.key} on your go in workshop.")
                merge(engine, cfg, url)
            done.append(url)
        except STOPS as stop:
            failed.append(f"{url}: {stop}")
    path.unlink()
    text = "\n".join([f"Approved and merged: {', '.join(done) or 'none'}.", *([f"Not merged: {'; '.join(failed)}"] if failed else [])])
    engine.answer(run, text, who="Workshop, on the person's go,")
    return text


def begin_review(engine: Engine, cfg: dict[str, Any], url: str, mode: str = "") -> Run:
    name, number = repo_of(cfg, url)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    settings = review_settings(cfg, repo)
    claimed = (mode or settings["mode"]) == "claimed"
    source = PullRequestSource(path, settings["claim"] if claimed else "none", chat_of(cfg))
    key = f"pr-{number}"
    again = engine.store.exists(name, key) and engine.review_ready(engine.store.load(name, key))
    return engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("review_pipeline", "review"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), claimed=claimed)


def begin_reply(engine: Engine, cfg: dict[str, Any], url: str) -> Run:
    name, number = repo_of(cfg, url)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    source = ReplySource(path, repo.get("bots", []))
    key = f"reply-{number}"
    old = engine.store.load(name, key) if engine.store.exists(name, key) else None
    again = old is not None and (engine.review_ready(old) or old.landed == "dropped")
    return engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("reply_pipeline", "reply"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), replying=True)


def begin_fix_ci(engine: Engine, cfg: dict[str, Any], url: str) -> Run:
    name, number = repo_of(cfg, url)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    source = CiSource(path)
    key = f"ci-{number}"
    again = engine.store.exists(name, key) and engine.store.load(name, key).status == "done"
    return engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("ci_pipeline", "fix-ci"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), fixing=True)


def begin_fix_conflict(engine: Engine, cfg: dict[str, Any], url: str) -> Run:
    name, number = repo_of(cfg, url)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    source = CiSource(path)
    key = f"conflict-{number}"
    again = engine.store.exists(name, key) and engine.store.load(name, key).status == "done"
    return engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("conflict_pipeline", "fix-conflict"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), fixing=True, resolving=True)


def take_me_to(engine: Engine, run: Run) -> None:
    """You asked for this talk, and it needs you now."""
    print(engine.explain(run))
    try:
        engine.tools.focus(run.pane)
    except STOPS:
        pass  # g on the board still goes there


def find_ticket(engine: Engine, cfg: dict[str, Any], ticket: str) -> tuple[str, str]:
    """The repo and key. A ticket's key, or words, which you've just typed, so they become the ticket being prepared."""
    first, slash, rest = ticket.partition("/")
    name, key = (first, rest.strip()) if slash and first in cfg["repos"] else ("", ticket.strip())
    if not name:
        if len(cfg["repos"]) != 1:
            raise KeyError(f"say which repo, as repo/key: {', '.join(cfg['repos'])}")
        name = next(iter(cfg["repos"]))
    if not TICKET_KEY.fullmatch(key):
        tickets = make_source(name, cfg["repos"][name], cfg.get("jira", {}))
        # An intent file's key is its name, and creating it again would write over it.
        if not (isinstance(tickets, MarkdownSource) and tickets.has(key)):
            title = re.split(r"(?<=[.!?])\s|\n", key, maxsplit=1)[0].rstrip(".!?")[:TITLE]
            key = tickets.create(title, key)
    if engine.store.exists(name, key):
        raise KeyError(f"{key} is already in delivery, so preparing it would change what's being built")
    return name, key


def prepare_source(cfg: dict[str, Any], name: str) -> PrepareSource:
    return PrepareSource(make_source(name, cfg["repos"][name], cfg.get("jira", {})), cfg.get("backlog", {}))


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


def take_suggestion(engine: Engine, ticket: str) -> str:
    """The size suggested for a ticket, removing what was saved to ask about it."""
    saved = engine.store.read(SIZING)
    used = [asked for asked, entry in saved.items() if entry["ticket"] == ticket]
    if not used:
        return ""
    found = [saved.pop(asked)["size"] for asked in used]
    engine.store.write(SIZING, saved)
    return found[-1]


def begin_prepare(engine: Engine, cfg: dict[str, Any], ticket: str, size: str = "") -> Run | None:
    """A new ticket gets as much preparing as its size says: L, or none given, is every talk, M is one, and S goes straight to the queue with no run."""
    name, key = find_ticket(engine, cfg, ticket)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    source, prep = prepare_source(cfg, name), f"prep-{key}"
    suggested = take_suggestion(engine, f"{name}/{key}")
    stages = source.stages(prep)
    new = not stages and not source.in_queue(prep)
    chosen, by = "", ""
    if new:
        # Both before any label changes, so a refusal writes nothing.
        if being_prepared(engine, name, key):
            raise Park(f"{key} is already being prepared.")
        if reason := source.guard(prep):
            raise Park(f"{key} can't be prepared: {reason}")
        held = "" if size else source.size(prep)
        chosen, by = size or held or "L", "you" if size else "label" if held else "default"
    which = ("medium_pipeline", "prepare-medium") if chosen == "M" else ("prepare_pipeline", "prepare")
    pipeline = None if chosen == "S" else load(repo.get(*which), path, name)  # before the label, as a broken file stops here
    if chosen:
        source.set_size(prep, chosen)
        engine.store.note(name, prep, "sized", size=chosen, by=by, suggested=suggested)
    if pipeline is None:
        source.move(prep, "designed")
        try:
            source.enqueue(prep)
        except Exception:
            source.dequeue(prep)  # it labels before it moves, and a queued ticket isn't asked its size
            raise
        source.sign(prep, "designed")  # last, so a move that fails leaves a ticket you can size again
        print(f"{name}/{key} is small, so it's queued with no talk. Delivery's tasks step plans it.")
        return None
    # One stage at a time, whichever the ticket has reached, so each talk can wait for its moment. Past the last, you want to go again.
    gates = [i for i, step in enumerate(pipeline["steps"]) if step.get("label") in stages]
    at = gates[-1] + 1 if gates else 0
    at = 0 if at == len(pipeline["steps"]) else at
    until = max(i for i, step in enumerate(pipeline["steps"]) if step.get("stage") == pipeline["steps"][at].get("stage")) + 1
    again = engine.store.exists(name, prep) and bool(engine.store.load(name, prep).landed)
    return engine.start(name, prep, path, repo.get("base", "main"), pipeline, source, restart=again, preparing=True, at=at, until=until)


def begin_sweep(engine: Engine, cfg: dict[str, Any], name: str, sweep: str) -> Run:
    repo = cfg["repos"][name]
    if going := next((r for r in engine.store.all() if r.repo == name and r.sweeping == sweep and not r.landed), None):
        raise Park(f"The {sweep} sweep on {name} is still going, as {going.key}.")
    seen = engine.store.read(SWEEPS)
    entry = seen.setdefault(f"{name}/{sweep}", {})
    source = SweepSource(make_source(name, repo, cfg.get("jira", {})), sweep, [])
    entry["last"] = engine.clock()  # before it starts, so one that can't doesn't try again every tick
    engine.store.write(SWEEPS, seen)
    key = f"sweep-{sweep}-{time.strftime('%Y%m%d', time.gmtime(engine.clock()))}"
    # A second one the same day takes the finished one's key.
    return engine.start(name, key, Path(repo["path"]).expanduser(), repo.get("base", "main"), load(f"sweep-{sweep}", Path(repo["path"]).expanduser(), name), source, restart=engine.store.exists(name, key), commands=repo.get("commands"), sweeping=sweep)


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
    save = (lambda work: locked(root, work, PATIENCE)) if root else (lambda work: work())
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

    save(record)


def being_prepared(engine: Engine, name: str, key: str) -> bool:
    prep = f"prep-{key}"
    return engine.store.exists(name, prep) and not engine.store.load(name, prep).landed


def advance_talks(engine: Engine) -> None:
    """Cheap enough for a refresh: one look at each talk's agent, so one you closed is noticed without the timer."""
    for run in engine.store.all():
        if run.status == "running" and run.phase == "prompted" and run.current and run.current.get("interactive"):
            engine.advance(run)


def advance_all(engine: Engine) -> None:
    for run in engine.store.all():
        run = engine.rework(engine.answered_in_pane(engine.answered_prompt(run)))  # the self-review agent goes idle once it has written the plan
        if run.status == "running":
            engine.advance(run)


def warm_tickets(engine: Engine) -> None:
    """The GitHub reads check_tickets makes, done before the lock so a tick holds it briefly. One that differs by then is read again live."""
    for run in engine.store.all():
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
        if run.blocked_at:
            engine.advance(engine.unblock(run))
        elif run.status == "done" and run.pr and not run.landed:
            engine.land(run)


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
        if not entry["had"] or engine.clock() - entry["at"] < APPROVALS_AFTER:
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
    """Asks again those who requested changes, and those a push cost an approval."""
    url = url.rstrip("/")
    name, number = repo_of(cfg, url)
    entries = engine.store.read(APPROVALS)
    entry = entries.get(url)
    lost = entry["lost"] if entry else []
    engine.tools.rerequest(Path(cfg["repos"][name]["path"]).expanduser(), number, lost)
    if not lost:
        return
    entry["lost"] = []  # only once GitHub has the request, so a failure leaves it offered
    if not entry["had"]:
        del entries[url]
    engine.store.write(APPROVALS, entries)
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


def warm_watched(engine: Engine, cfg: dict[str, Any]) -> None:
    """The GitHub reads watch_prs makes, done before the lock like warm_tickets."""
    for run in watched_runs(engine, cfg):
        for read in ("health", "conversation"):
            try:
                engine.tools.warm(read, run.pr)
            except STOPS:
                pass  # watch_prs reads it live and reports what failed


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
        owner_repo, number = "/".join(merged.pr.split("/")[-4:-2]), merged.pr.rsplit("/", 1)[-1]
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
            reverted = outcomes.reverts(commits, owner_repo, number, commit, merged.at)
            look.reverted = reverted[0][0] if reverted else ""
        try:
            source = make_source(merged.repo, repo, cfg.get("jira", {}))
            timeline = engine.tools.timeline(merged.pr) + (source.timeline(merged.key) if hasattr(source, "timeline") else [])
            look.fixes = list(dict.fromkeys(outcomes.fixes(timeline, owner_repo, number, commit, merged.at, reverted)))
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
    noted = {(e["type"], e["repo"], e["pr"], e.get("fix", "")) for e in engine.store.history() if e["type"] in ("reverted", "followed_up", "reopened")}
    state = engine.store.read(outcomes.STATE)
    closed: dict[str, float] = state.get("closed", {})  # each PR whose ticket it saw closed, and when it last did
    for look in looked:
        repo, key, pr = look.merged.repo, look.merged.key, look.merged.pr
        for reason in look.failed:
            engine.store.note(repo, key, "check_failed", reason=reason)
        if look.reverted and ("reverted", repo, pr, "") not in noted:
            engine.store.note(repo, key, "reverted", pr=pr, commit=look.reverted)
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


def watch_prs(engine: Engine, cfg: dict[str, Any]) -> None:
    """One look at each watched PR, starting a fix or a reply where one is due."""
    end_watches(engine, cfg)
    for run in watched_runs(engine, cfg):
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


def stack_on(engine: Engine, repo: dict[str, Any], name: str, reason: str) -> Run | None:
    """The run a blocked ticket can start on top of: its one blocker's, with a PR open, in a repo that stacks."""
    blocker = re.fullmatch(r"blocked by #?([\w.-]+)\.", reason)
    if not repo.get("stack") or not blocker or not engine.store.exists(name, blocker[1]):
        return None
    below = engine.store.load(name, blocker[1])
    if not below.pr or below.landed or below.merged_by or below.on_a_pr:
        return None
    depth, layer = 1, below
    while layer.below and engine.store.exists(name, layer.below):
        depth, layer = depth + 1, engine.store.load(name, layer.below)
    return below if depth < STACK_DEPTH else None


def running(engine: Engine) -> list[Run]:
    return [r for r in engine.store.all() if r.status == "running" and not r.preparing and not r.wake_at]  # a talk waits on you, so it takes no slot


def work_of(cfg: dict[str, Any]) -> Work:
    """Your hours, which any wait on you is counted in."""
    return hours_of(cfg.get("throttle", {}))


def look_after(engine: Engine, cfg: dict[str, Any]) -> None:
    """Every 5 minutes, with no API calls: reminds you of what's waited, and puts each run's state back in herdr's sidebar, which forgets it on a restart."""
    runs = engine.store.all()
    for run in runs:
        engine.show(run)
    found = waiting(runs, engine.store.read(SNAPSHOT).get("prs", {}).get("items", []), engine.reviewable, engine.store.history())
    remind(engine.store, found, time.time(), engine.tools.notify, work_of(cfg))


def read_limits(engine: Engine) -> None:
    engine.throttle.update(engine.tools.claude_usage())


def your_pile(engine: Engine, cfg: dict[str, Any]) -> str:
    limit = cfg.get("max_waiting", 0)
    return full_pile(engine.store.all(), engine.store.read(SNAPSHOT).get("prs", {}).get("items", []), limit) if limit else ""


def no_room(engine: Engine, cfg: dict[str, Any]) -> bool:
    active = running(engine)
    return len(active) >= cfg.get("max_active", 2) or bool(engine.throttle.hold_new(len(active)) or your_pile(engine, cfg))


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


def consult_lead(engine: Engine, cfg: dict[str, Any]) -> list[tuple[str, str, str, dict[str, Any]]]:
    """The lead agent's looks, which change no run, so they run outside the lock."""
    found: list[tuple[str, str, str, dict[str, Any]]] = []
    settings = cfg.get("lead", {})
    for run in engine.store.all():
        if seen := lead.consult(engine, run, settings):
            found.append((run.repo, run.key, "question", seen))
        elif stop := lead.consult_stopped(engine, run, settings):
            found.append((run.repo, run.key, "stop", stop))
    return found


def ask_lead(engine: Engine, cfg: dict[str, Any], consulted: list[tuple[str, str, str, dict[str, Any]]] | None = None) -> None:
    """Applies what the lead agent found, only where the run still asks the same thing: you may have answered meanwhile."""
    for repo, key, kind, found in consult_lead(engine, cfg) if consulted is None else consulted:
        run = engine.store.load(repo, key)
        if kind == "question" and lead.question(run) == found["question"]:
            lead.settle(engine, run, found)
        elif kind == "stop" and lead.stopped(run) == found["seen"]["question"]:
            lead.settle_stopped(engine, run, found)


def timed_tick(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    """Reads that change nothing run outside the lock, so what you ask for meanwhile waits less. The board polls after, even when the workshop is full."""
    read_limits(engine)
    warm_tickets(engine)
    warm_watched(engine, cfg)
    looked_before = engine.store.read(outcomes.STATE).get("looked", 0)
    looked = look_outcomes(engine, cfg)
    consulted = consult_lead(engine, cfg)
    check_chat(engine, cfg, root)
    started = time.monotonic()
    if locked(root, lambda: tick(engine, cfg, consulted, looked)):
        print(f"Held the lock for {time.monotonic() - started:.1f}s")
    else:
        look_again(engine, looked_before, looked)
    poll(cfg, engine.store)


def tick(engine: Engine, cfg: dict[str, Any], consulted: list[tuple[str, str, str, dict[str, Any]]] | None = None, looked: list[Look] | None = None) -> None:
    """Move every run on, then start ready tickets while there's room. Polling costs no tokens, except the lead agent's look at a new question or stop. Given what the lead agent found outside the lock, the chat check ran there too."""
    advance_all(engine)
    ask_lead(engine, cfg, consulted)
    check_tickets(engine)
    check_approvals(engine)
    restack_all(engine)
    watch_prs(engine, cfg)
    check_outcomes(engine, cfg, looked)
    if consulted is None:
        check_chat(engine, cfg)
    start_ready(engine, cfg)
    start_sweeps(engine, cfg)


def queue_held(cfg: dict[str, Any]) -> dict[str, str]:
    """Makes the move q makes, for a ticket labelled in Jira itself. One it can't move says why under status."""
    stuck: dict[str, str] = {}
    for name, repo in cfg["repos"].items():
        source = make_source(name, repo, cfg.get("jira", {}))
        for key in source.held() if hasattr(source, "held") else []:
            try:
                source.move(key, "queued")
                print(f"{name}: moved {key} out of a status the timer skips")
            except STOPS as failed:
                stuck[f"{name}/{key}"] = f"Queued, but held in a status the timer skips: {failed}"
    return stuck


def start_ready(engine: Engine, cfg: dict[str, Any]) -> None:
    if no_room(engine, cfg):
        return
    skipped: dict[str, str] = queue_held(cfg)
    for name, repo in cfg["repos"].items():
        source = make_source(name, repo, cfg.get("jira", {}))
        for key in engine.in_order(name, source.ready()):
            if engine.store.exists(name, key) or being_prepared(engine, name, key):
                continue
            below = None
            if (reason := source.guard(key)) and not (below := stack_on(engine, repo, name, reason)):
                skipped[f"{name}/{key}"] = reason
                continue
            print(f"{name}: starting {key}" + (f" on {below.key}" if below else ""))
            begin(engine, cfg, name, key, below=below)
            if no_room(engine, cfg):
                save_skipped(skipped)
                return
    save_skipped(skipped)


def save_skipped(skipped: dict[str, str]) -> None:
    (state_root() / "skipped.json").write_text(json.dumps(skipped, indent=2), encoding="utf-8")


def show_status(engine: Engine, cfg: dict[str, Any], as_json: bool = False) -> None:
    runs = engine.store.all()
    held = engine.throttle.hold_new(len(running(engine))) or your_pile(engine, cfg)
    file = state_root() / "skipped.json"
    found = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    skipped = {ticket: reason for ticket, reason in found.items() if not engine.store.exists(*ticket.split("/", 1))}
    if as_json:
        fields = ("repo", "key", "label", "status", "reason", "held", "pr", "landed", "branch", "worktree", "begun")
        listed = [{f: getattr(run, f) for f in fields} | {"step": run.current["id"] if run.current else ""} for run in runs]
        print(json.dumps({"runs": listed, "held": held, "skipped": skipped}, indent=2))
        return
    for run in runs:
        step = run.current["id"] if run.current else "-"
        print(f"{run.label:9} {run.repo}/{run.key} {step} {run.held or run.reason or run.pr}")
    if held:
        print(f"held     new tickets: {held}")
    for ticket, reason in skipped.items():
        print(f"skipped  {ticket} {reason}")


def show_needs_you(engine: Engine) -> None:
    for run in engine.store.all():
        if run.status in ("parked", "waiting"):
            print(f"{run.label:9} {run.repo}/{run.key} {run.reason}\n          {engine.next_action(run)}")


def show_refresh(cfg: dict[str, Any], store: Store) -> None:
    snapshot = poll(cfg, store)
    for name, repo in snapshot["repos"].items():
        print(f"{name}: {repo['error'] or str(len(repo['items'])) + ' open'}")
    print(f"PRs: {snapshot['prs']['error'] or len(snapshot['prs']['items'])}")


def show_doctor(cfg: dict[str, Any], launch: bool) -> int:
    results = doctor(cfg, launch, state_root() / "runs", agent_token(cfg))
    for r in results:
        said = r.note if r.ok else r.detail
        print(f"{'ok  ' if r.ok else 'FAIL'} {r.name}{': ' + said if said else ''}")
    return 0 if all(r.ok for r in results) else 1


ADVANCE_WAIT = 180  # seconds, longer than a tick takes, the lead agent's look included


def locked(root: Path, work: Callable[[], None], patience: float = 0) -> bool:
    deadline = time.monotonic() + patience
    with (root / "lock").open("w") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    return False  # another tick has this; the next one catches up
                time.sleep(0.2)
        work()
        return True


def waited(root: Path, work: Callable[[], None]) -> None:
    """For what a person asks for, which no later tick would pick up, so it waits its turn rather than give up."""
    if locked(root, work):
        return
    print("Workshop is busy. This runs as soon as it's free.", file=sys.stderr, flush=True)
    if not locked(root, work, PATIENCE):
        raise ToolError(f"Workshop stayed busy for {PATIENCE // 60} minutes, so nothing happened.")


def here() -> str:
    """The checkout of the pane the popup opened over."""
    pane = os.environ.get("HERDR_ACTIVE_PANE_ID")
    cwd = run_json("herdr", "pane", "get", pane)["result"]["pane"]["cwd"] if pane else os.getcwd()
    return run("git", "rev-parse", "--show-toplevel", cwd=cwd).strip()


def post_review(path: str, *args: str) -> int:
    code = subprocess.run([str(Path.home() / ".config/herdr/bin/hunk-pr-push"), *args, path]).returncode
    if code == 0:
        refresh_soon()
        time.sleep(SHOWN_SECONDS)
    return code


def finish_choices(changed: list[str], draft: bool) -> list[tuple[str, str, str]]:
    """Only what can happen now: posting needs a clean tree, and a PR is marked ready once."""
    if draft:
        found = [("r", "push the fixes and mark the PR ready" if changed else "mark the PR ready", "ready")]
    else:
        found = [("p", "push the fixes", "push")] if changed else []
    return found + ([("c", "post the review notes as a PR comment", "comment")] if not changed else [])


def pick() -> str:
    """One key: a popup is a quick go, not a form. Enter alone picks nothing, so it can't send anything."""
    if not sys.stdin.isatty():
        try:
            return input().strip().lower()
        except EOFError:
            return ""
    saved = termios.tcgetattr(0)
    try:
        tty.setcbreak(0)
        return sys.stdin.read(1).strip().lower()
    finally:
        termios.tcsetattr(0, termios.TCSADRAIN, saved)
        print()


def finish_review(engine: Engine, run: Run, path: str, cfg: dict[str, Any], root: Path) -> int:
    """Going visible in one step: anything new shows first, then after your go the claim goes out just before the review."""
    source = engine.source_for(run)
    started = time.time()
    settings = review_settings(cfg, cfg["repos"][run.repo])
    standing = source.standing(run.key)
    held = ("--no-approve", "CI is failing, so this can't be approved.") if settings["block_failing_ci"] and standing["failing"] else ()
    if standing["copilot"]:
        print(f"Copilot comments unresolved: {standing['copilot']}")
    if (chat := chat_of(cfg)) and (chat.message(run.pr) or {}).get("taken"):
        print("Someone has reacted to this ask in chat.")
    if run.claimed or source.action == "none":
        code = post_review(path, *held)
    else:
        for seen in source.activity(run.key, run.begun):
            print(f"Since you started: {seen}")
        code = post_review(path, *held, "--before", f"{Path.home()}/.local/bin/workshop claim {run.repo}/{run.key}")
    if code == 0:
        waited(root, lambda: engine.posted(engine.store.load(run.repo, run.key)))
    if code == 0 and settings["after_post"] == "chat-reply":
        offer_reply(run, source, chat, started)
    if code == 0:
        step_away(engine, run, root)
    return code


def step_away(engine: Engine, run: Run, root: Path) -> None:
    refresh_soon()
    waited(root, lambda: engine.leave(engine.store.load(run.repo, run.key)))


def refresh_soon() -> None:
    """The board only sees files, and this happened on GitHub. On its own, as the popup is about to close."""
    subprocess.Popen([str(Path.home() / ".local/bin/workshop"), "refresh"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def offer_reply(run: Run, source: Any, chat: Chat | None, started: float) -> None:
    """A go of its own, as the words only exist once your review does, and they go out as you. The review stands whatever happens here."""
    if chat is None or chat.message(run.pr) is None or not (decided := source.decided(run.key, started)):
        return
    text = DECIDED.get(decided, "Reviewed.")
    try:
        emoji = chat.outcome(decided, source.standing(run.key))
    except STOPS:
        emoji = []
    marks = f" and add {', '.join(emoji)}" if emoji else ""
    try:
        only = ", [r] reactions only" if emoji else ""
        answer = input(f'\nReply in the chat thread: "{text}"{marks}\n[enter] send it{only}, [n] skip, or type your own: ').strip()
    except EOFError:
        return
    if answer.lower() == "n":
        return
    steps = [] if emoji and answer.lower() == "r" else [lambda: chat.reply(run.pr, answer or text)]
    if emoji:
        steps.insert(0, lambda: chat.settle(run.pr, emoji))
    while steps:
        try:
            steps[0]()
            steps.pop(0)
            continue
        except STOPS as failed:
            print(f"The review is posted, but the reply failed: {failed}")
        try:
            if input("[enter] try again, [n] skip: ").strip().lower() == "n":
                return
        except EOFError:
            return
    print("Replied.")


def finish_reply(engine: Engine, run: Run, path: str, root: Path) -> int:
    """Shows everything that would leave this machine, then one go for all of it."""
    behind = engine.tools.unpushed(Path(path), run.branch)
    changed = engine.tools.changes(Path(path)) + ([f"{behind} commit(s) not pushed"] if behind else [])
    print(f"{run.repo}/{run.key}  {run.pr}")
    print("\n".join(["Fixes to push:", *changed]) if changed else "No fixes to push.")
    replies = engine.replies(run)
    print(f"\n{len(replies)} repl{'y' if len(replies) == 1 else 'ies'} to post:")
    for reply in replies:
        print(f"\n  On {reply.get('about') or reply['comment'] or 'the PR'}:\n  {reply['reply']}" + ("\n  (and the commit it's fixed in)" if reply.get("fixed") else ""))
    print("\nTo change any of it, tell the agent here, or edit the fixes in the worktree.\n")
    print("[y] push, post and ask for another look, [n] cancel: ", end="", flush=True)
    if pick() != "y":
        return 0
    outcome = [""]

    def act() -> None:
        try:
            engine.send_replies(engine.store.load(run.repo, run.key))
            outcome[0] = "Pushed, posted and asked for another look."
        except STOPS as failed:
            outcome[0] = str(failed)

    waited(root, act)
    print(outcome[0])
    if not engine.store.load(run.repo, run.key).replied:
        return 1  # the popup stays, so the reason can be read
    time.sleep(SHOWN_SECONDS)
    step_away(engine, run, root)
    return 0


def finish(engine: Engine, root: Path, cfg: dict[str, Any]) -> int:
    """Ends a review from the workspace it happened in. Anything that isn't a delivered run is a plain PR review."""
    waited(root, lambda: None)  # a run shows done before its notes reach hunk, and whoever is loading them holds the lock
    path = here()
    if replying := next((r for r in engine.store.all() if r.worktree == path and r.replying and engine.review_ready(r) and not r.replied), None):
        return finish_reply(engine, replying, path, root)
    if reviewing := next((r for r in engine.store.all() if r.worktree == path and r.reviewing), None):
        return finish_review(engine, reviewing, path, cfg, root)
    delivered = next((r for r in engine.store.all() if r.worktree == path and engine.delivered(r)), None)
    if delivered is None:
        return post_review(path)
    behind = engine.tools.unpushed(Path(path), delivered.branch)
    changed = engine.tools.changes(Path(path)) + ([f"{behind} commit(s) not pushed"] if behind else [])
    print(f"{delivered.repo}/{delivered.key}  {delivered.pr}")
    print("\n".join(["Changed since the PR:", *changed]) if changed else "Nothing has changed since the PR.")
    print("\nTo change it, comment in hunk and send those to the agent with prefix+shift+s.\n")
    choices = finish_choices(changed, engine.reviewable(delivered))
    for key, label, _ in choices:
        print(f"[{key}] {label}")
    print("[n] cancel: ", end="", flush=True)
    answer = pick()
    action = next((a for key, _, a in choices if key == answer), "")
    if action == "comment":
        return post_review(path, "--as", "comment")
    if action:
        outcome = [""]
        done = [False]

        def act() -> None:
            try:
                # You may have taken a while to choose, and a tick can have moved it on.
                now = engine.store.load(delivered.repo, delivered.key)
                engine.push_fixes(now) if action == "push" else engine.ready(now)
                outcome[0], done[0] = "Pushed." if action == "push" else "Marked ready.", True
            except STOPS as failed:
                outcome[0] = str(failed)

        waited(root, act)
        print(outcome[0])
        if not done[0]:
            return 1  # the popup stays, so the reason can be read
        refresh_soon()
        time.sleep(SHOWN_SECONDS)
        if action == "ready":
            try:
                engine.tools.open_board()
            except STOPS:
                pass  # you'd only stay where you are
    return 0


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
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
    if bad := bad_commands(cfg) or bad_watch(cfg):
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
    engine = Engine(Tools(token), Store(root), source_for(cfg), Throttle(usage_path(), cfg.get("throttle", {}), root=root), prefix=prefix, budget_for=budget_for(cfg), qa_minutes_for=qa_minutes_for(cfg), flaky_for=flaky_for(cfg))
    try:
        match command:
            case "tick":
                timed_tick(engine, cfg, root)
            case "advance":
                locked(root, lambda: advance_all(engine), ADVANCE_WAIT)  # an agent's event comes once, so a busy tick mustn't drop it
            case "start":
                waited(root, lambda: print(engine.explain(begin(engine, cfg, argv[1], argv[2], "--override" in argv, "--restart" in argv))))
            case "status":
                show_status(engine, cfg, "--json" in argv)
            case "needs-you":
                show_needs_you(engine)
            case "explain":
                print(engine.explain(engine.store.find(argv[1])))
            case "resume":
                waited(root, lambda: print(engine.explain(engine.resume(engine.store.find(argv[1]), person=True))))
            case "pr":
                mode = "claimed" if "--claimed" in argv else "silent" if "--silent" in argv else ""
                waited(root, lambda: print(engine.explain(begin_review(engine, cfg, argv[1], mode))))
            case "rerequest":
                waited(root, lambda: rerequest(engine, cfg, argv[1]))
            case "merge":
                waited(root, lambda: print(merge(engine, cfg, argv[1])))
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
                waited(root, lambda: print(engine.explain(engine.retry(engine.store.find(argv[1]), " ".join(argv[2:]), accept_hooks=True))))
            case "pass":
                waited(root, lambda: print(engine.explain(engine.accept(engine.store.find(argv[1]), " ".join(argv[2:])))))
            case "drop":
                waited(root, lambda: print(engine.explain(engine.drop(engine.store.find(argv[1]), " ".join(argv[2:])))))
            case "list":
                for name, repo in cfg["repos"].items():
                    print(name, *make_source(name, repo, cfg.get("jira", {})).ready())
            case "doctor":
                return show_doctor(cfg, "--no-launch" not in argv)
            case "schedule":
                print(schedule(argv[1:]))
            case "stats":
                print(stats(engine.store.history(), work_of(cfg)))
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
