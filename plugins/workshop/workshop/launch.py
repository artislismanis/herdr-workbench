"""What the command line and the tick both use: the config, the run lock, and starting a run."""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast

from . import autoapprove, work_item_copy, workstreams
from .backlog import SNAPSHOT, github_repo
from .boardview import DONE_HOURS, Standing, Work, full_pile
from .chat import Chat
from .engine import STOPS, SWEEPS, Engine, Park
from .engine_base import delivers, has_priority, holding, pr_key, sharing, size_named, waits_reason, note_left_out
from .gh_login import read_token
from .keep import WATCH_DAYS
from .pipeline import RISKS, PipelineError, config, config_path, load, state_root, whole
from .profiles import RISK, analysis, can_prepare, cell_for, cell_of, check, choose, floor_in, preparing, raise_to, stand_in, where_of
from .shell import ToolError
from .sources import CLAIMS, CheckSource, CiSource, EditableSource, IndependentSource, MarkdownSource, MultiSource, PrepareSource, PullRequestSource, ReplySource, Source, SweepSource, WorkItem, bad_sources, failures, for_key, make_source, needs_labels
from .store import SIZING, Run, Store
from .throttle import hours_of
from .tools import Tools


PATIENCE = 15 * 60  # seconds a person's command waits its turn, as what you ask for no later tick picks up

WORK_ITEM_KEY = re.compile(r"\d+|[A-Z][A-Z0-9]*-\d+")

TITLE = 72

OVERLAP_WAITS = ("merge", "pr")  # what a work item waits for when a started run plans to change one of its files
STACK_DEPTH = 5  # layers at most: more needs a new plan, not another layer
ACTS = ("fix", "install", "land", "merge", "resume", "tickets")  # the chores `[lead] act` may hand the lead

def review_settings(cfg: dict[str, Any], repo: dict[str, Any]) -> dict[str, str]:
    """Yours, and a repo's can differ. The defaults assume nothing about how a team claims reviews."""
    found = {"mode": "silent", "claim": "none", "after_post": "none", "block_failing_ci": False, "copilot": False} | cfg.get("review", {}) | repo.get("review", {})
    if found["mode"] not in ("silent", "claimed") or found["claim"] not in CLAIMS or found["after_post"] not in ("none", "chat-reply"):
        raise KeyError(f"[review] takes mode silent or claimed, claim {', '.join(CLAIMS)}, and after_post none or chat-reply")
    if "chat" in (found["claim"].split("-")[0], found["after_post"].split("-")[0]) and "chat" not in cfg:
        raise KeyError("a chat claim or reply needs a [chat] table")
    return found

def agent_token(cfg: dict[str, Any]) -> str:
    """The token the gh and git of builders use, or "" with none set. One that's set and can't be read raises, as agents would quietly get your login instead."""
    return read_token(cfg, "agent_token_file")


def read_only_token(cfg: dict[str, Any]) -> str:
    """The token the gh and git of steps that only read use, or "" with none set. Raises like agent_token."""
    return read_token(cfg, "read_only_token_file")


def lead_token(cfg: dict[str, Any]) -> str:
    """The token the gh and git of the Principal and Leads use, or "" with none set. Raises like agent_token."""
    return read_token(cfg, "lead_token_file")


def chat_of(cfg: dict[str, Any]) -> Chat | None:
    return Chat(cfg["chat"], Store(state_root()), Tools(agent_token(cfg), read_only_token(cfg)).claude) if "chat" in cfg else None

def _work_item_of(store: Store, cfg: dict[str, Any], delivery: Run) -> WorkItem:
    """The work item of a run under review, from that run's copy."""
    return work_item_copy.kept(store, delivery, lambda: make_source(delivery.repo, for_key(cfg["repos"][delivery.repo], delivery.key), cfg.get("jira", {})))[0]

def _gone(run: Run) -> WorkItem:
    raise KeyError(f"{run.key} has no delivery run to read the work item from")

def source_for(cfg: dict[str, Any]) -> Callable[[Run], Source]:
    def find(run: Run) -> Source:
        repo = cfg["repos"][run.repo]
        path = Path(repo["path"]).expanduser()
        if run.preparing:
            return PrepareSource(make_source(run.repo, repo, cfg.get("jira", {})), cfg.get("backlog", {}))
        if run.sweeping:
            declined = Store(state_root()).read(SWEEPS).get(f"{run.repo}/{run.sweeping}", {}).get("declined", [])
            return SweepSource(make_source(run.repo, repo, cfg.get("jira", {})), run.sweeping, declined, repo.get("sweep_into", ""), cfg.get("backlog", {}))
        if run.independent:
            store = Store(state_root())
            delivery = next((r for r in store.all() if r.repo == run.repo and (r.key == run.check_of or r.reviewed_by == run.key)), None)
            return (CheckSource if run.check_of else IndependentSource)(path, lambda: _work_item_of(store, cfg, delivery) if delivery else _gone(run))
        if run.replying:
            return ReplySource(path, repo.get("bots", []), run.review_findings)
        if run.fixing:
            return CiSource(path)
        return PullRequestSource(path, review_settings(cfg, repo)["claim"], chat_of(cfg)) if run.reviewing else make_source(run.repo, repo, cfg.get("jira", {}))

    return find

FOLLOW_UP_FIELDS = ("parent", "size", "risk", "labels")

def follow_up(engine: Engine, cfg: dict[str, Any], run: Run, path: str) -> str:
    """Work the person leaves out of this run, filed like its work item but not prepared or queued. Workshop holds the Jira token, so an agent files it without seeing the token."""
    title, _, body = Path(path).read_text(encoding="utf-8").strip().partition("\n")
    if not (title := title.lstrip("# ").strip()):
        raise KeyError(f"{path} needs the title on its first line")
    lines, fields = body.strip().split("\n"), {}
    while lines and (name := lines[0].partition(":")[0].strip().lower()) in FOLLOW_UP_FIELDS:
        fields[name] = lines.pop(0).partition(":")[2].strip()
    if "labels" in fields:
        fields["labels"] = [label.strip() for label in fields["labels"].split(",") if label.strip()]
    source = engine.outlet(run, PrepareSource(make_source(run.repo, cfg["repos"][run.repo], cfg.get("jira", {})), cfg.get("backlog", {})))
    rating = source.rating(size_named(fields.get("size", "")), fields.pop("risk", "").lower())
    fields["labels"] = list(dict.fromkeys([*fields.get("labels", []), *rating]))
    if needs_labels(cfg["repos"][run.repo], run.work_item) and (why := source.unrated(fields["labels"])):
        raise KeyError(f"{path} {why} Add a `size:` line, a choice of the estimate or else S, M or L, and a `risk:` line of low, medium or high. Where the estimate has no such size, name the size label on the `labels:` line.")
    key = source.hand_on_new(run.key, "", title, "\n".join(lines).strip(), **fields)
    engine.store.event(run, "follow_up_filed", work_item=key)
    return key

def budget_for(cfg: dict[str, Any]) -> Callable[[Run], float]:
    """A repo's max_usd beats the top level's, and 0 turns it off. Where neither is set, the run's profile cell gives one. A run whose repo has left the config has none."""

    def find(run: Run) -> float:
        repo = cfg.get("repos", {}).get(run.repo)
        return 0 if repo is None else repo.get("max_usd", cfg.get("max_usd", run.cell_usd))

    return find

def risk_for(cfg: dict[str, Any]) -> Callable[[Run], str]:
    """The highest risk the run's work item is labelled with, or none. A PR's run and a sweep have no work item, and one whose repo has left the config has none."""

    def find(run: Run) -> str:
        if run.on_a_pr or run.sweeping or run.repo not in cfg.get("repos", {}):
            return ""
        source = prepare_source(cfg, run.repo)
        held = {label.lower() for label in source.work_item.labels(run.work_item)}
        return next((risk for risk in reversed(RISKS) if source._risk_label(risk).lower() in held), "")

    return find

def needs_labels_for(cfg: dict[str, Any]) -> Callable[[Run], bool]:
    return lambda run: needs_labels(cfg.get("repos", {}).get(run.repo, {}), run.work_item)

def bad_budget(cfg: dict[str, Any]) -> bool:
    """Checked at startup, as a wrong type would only fail once a step ends, outside what stops a run cleanly."""
    found = [table["max_usd"] for table in (cfg, *cfg.get("repos", {}).values()) if "max_usd" in table]
    return any(isinstance(value, bool) or not isinstance(value, (int, float)) or not value >= 0 for value in found)

def budget_stops_for(cfg: dict[str, Any]) -> Callable[[Run], bool]:
    """A repo's budget_stop beats the top level's. False keeps the notices and never stops the run."""
    return lambda run: cfg.get("repos", {}).get(run.repo, {}).get("budget_stop", cfg.get("budget_stop", True))

def prose_skills(cfg: dict[str, Any]) -> dict[str, str]:
    """The top level's prose_skill under "" and each repo's own under its name."""
    return {name: table["prose_skill"] for name, table in {"": cfg, **cfg.get("repos", {})}.items() if "prose_skill" in table}


def bad_prose_skill(cfg: dict[str, Any]) -> bool:
    return any(not isinstance(value, str) or not value.strip() for value in prose_skills(cfg).values())


def bad_budget_stop(cfg: dict[str, Any]) -> bool:
    """Checked at startup, as bad_budget is."""
    return any(not isinstance(table["budget_stop"], bool) for table in (cfg, *cfg.get("repos", {}).values()) if "budget_stop" in table)

QUARANTINE_AFTER = 3  # failed runs of a work item in a row

def quarantine_after_for(cfg: dict[str, Any]) -> Callable[[Run], int]:
    """The repo's quarantine_after, 0 to never quarantine. A run whose repo has left the config has none."""

    def find(run: Run) -> int:
        repo = cfg.get("repos", {}).get(run.repo)
        return 0 if repo is None else repo.get("quarantine_after", QUARANTINE_AFTER)

    return find

def bad_queue(cfg: dict[str, Any]) -> str:
    """Checked at startup, as bad_commands is."""
    for name, repo in cfg.get("repos", {}).items():
        for key in ("quarantine_after", "max_open_prs"):
            count = repo.get(key, 0)
            if not whole(count, 0):
                return f"repos.{name}.{key} must be a whole number, 0 or more"
        if repo.get("overlap_waits_for", "pr") not in OVERLAP_WAITS:
            return f"repos.{name}.overlap_waits_for must be \"merge\" or \"pr\""
        never = repo.get("never_holds", [])
        if not isinstance(never, list) or not all(isinstance(one, str) and one.strip() for one in never):
            return f"repos.{name}.never_holds must be a list of files or parts, none of them empty"
    return "" if whole(cfg.get("max_load", 0), 0) else "max_load must be a whole number, 0 or more"

def qa_minutes_for(cfg: dict[str, Any]) -> Callable[[Run], int]:
    """The repo's own time limit for qa, or 0 to keep the step's."""
    return lambda run: cfg.get("repos", {}).get(run.repo, {}).get("qa_minutes", 0)

def bad_liveness(cfg: dict[str, Any]) -> str:
    """Checked at startup, as bad_commands is."""
    for key in ("quiet_minutes", "prompt_minutes", "stall_minutes"):
        minutes = cfg.get(key, 1)
        if not whole(minutes, 1):
            return f"{key} must be a whole number, 1 or more"
    return ""

def overlap_waits_for(cfg: dict[str, Any]) -> Callable[[Run], str]:
    """Whether a shared file holds a run until the other PR merges or until it opens."""
    return lambda run: cfg.get("repos", {}).get(run.repo, {}).get("overlap_waits_for", "pr")

def flaky_for(cfg: dict[str, Any]) -> Callable[[Run], list[str]]:
    """The names of the repo's checks that get one rerun when they fail."""
    return lambda run: cfg.get("repos", {}).get(run.repo, {}).get("flaky_checks", [])

def bad_commands(cfg: dict[str, Any]) -> str:
    """What's wrong with a repo's commands, qa_minutes or flaky_checks, if anything. Checked at startup, as it would otherwise only fail once a run reaches it."""
    for name, repo in cfg.get("repos", {}).items():
        minutes = repo.get("qa_minutes", 1)
        if not whole(minutes, 1):
            return f"repos.{name}.qa_minutes must be a whole number, 1 or more"
        flaky = repo.get("flaky_checks", [])
        if not isinstance(flaky, list) or not all(isinstance(one, str) and one.strip() for one in flaky):
            return f"repos.{name}.flaky_checks must be a list of check names, none of them empty"
        commands = repo.get("commands", {})
        if not isinstance(commands, dict):
            return f"repos.{name}.commands must be a table"
        if "touched" in commands:
            touched = commands["touched"]
            if not isinstance(touched, dict) or not touched or not all(p.strip() and not p.startswith("/") and isinstance(c, str) and "{files}" in c for p, c in touched.items()):
                return f"repos.{name}.commands.touched must be a table of test file patterns, each from the repo's root, with a command that holds {{files}}"
            if "qa" not in commands:
                return f"repos.{name}.commands.touched needs a qa command beside it, for the quick checks"
        for step, command in commands.items():
            if step == "touched":
                continue
            single = step in ("ci", "ci_by_hand", "ci_status", "test")  # test is given one test's id
            steps = command if isinstance(command, list) and not single else [command]
            if not steps or not all(isinstance(one, str) and one.strip() for one in steps):
                return f"repos.{name}.commands.{step} must be a command" + ("" if single else " or a list of commands") + ", none of them empty"
    return ""

def auto_approve_for(cfg: dict[str, Any]) -> Callable[[Run], list[str]]:
    """The sources your own config.toml switches on for the run's repo, never the repo's files."""
    return lambda run: autoapprove.on(run.repo, cfg.get("repos", {}).get(run.repo, {}))

def adrs_for(cfg: dict[str, Any]) -> Callable[[Run], bool]:
    return lambda run: cfg.get("repos", {}).get(run.repo, {}).get("decisions", False) is True

def bad_watch(cfg: dict[str, Any]) -> str:
    for name, repo in cfg.get("repos", {}).items():
        if not isinstance(repo.get("watch", False), bool):
            return f"repos.{name}.watch must be true or false"
        if not isinstance(repo.get("decisions", False), bool):
            return f"repos.{name}.decisions must be true or false"
        days = repo.get("watch_days", WATCH_DAYS)
        if not whole(days, 1):
            return f"repos.{name}.watch_days must be a whole number, 1 or more"
        bots = repo.get("bots", [])
        if not isinstance(bots, list) or not all(isinstance(bot, str) for bot in bots):
            return f"repos.{name}.bots must be a list of logins"
    return ""

def bad_lead(cfg: dict[str, Any]) -> str:
    """Checked at startup, as bad_commands is."""
    lead = cfg.get("lead", {})
    if not isinstance(lead, dict):
        return "lead must be a table"
    name = lead.get("name", "Principal")
    if not (isinstance(name, str) and name.strip()):
        return "lead.name must be text, and not blank"
    act = lead.get("act", [])
    if not isinstance(act, list) or not all(isinstance(word, str) for word in act) or set(act) - set(ACTS):
        return f"lead.act must be a list of words from {', '.join(ACTS)}"
    if not isinstance(lead.get("block_questions", True), bool):
        return "lead.block_questions must be true or false"
    if not isinstance(lead.get("remote_control", False), bool):
        return "lead.remote_control must be true or false"
    return ""

def acts_of(cfg: dict[str, Any]) -> frozenset[str]:
    """The chores the lead does on its own, from `[lead] act`."""
    return frozenset(cfg.get("lead", {}).get("act", []))

def bad_repo_sources(cfg: dict[str, Any]) -> str:
    """Checked at startup, as bad_commands is."""
    return next((wrong for name, repo in cfg.get("repos", {}).items() if (wrong := bad_sources(name, repo))), "")

def work_item_pipeline(name: str, repo: dict[str, Any]) -> dict[str, Any]:
    return load(repo.get("pipeline", "ticket"), Path(repo["path"]).expanduser(), name)

class BadFloor(Park):
    """A work item's profile floor can't be used, so the work item is held unclaimed."""

def floor_of(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> str:
    """The floor the work item's description asks for, read without its comments, so only those who can edit it set one. A repo's own pipeline has none."""
    repo = for_key(cfg["repos"][name], key)
    if "pipeline" in repo:
        return ""
    source = cast(EditableSource, make_source(name, repo, cfg.get("jira", {})))
    try:
        floor = floor_in(source.body(key))
    except PipelineError as bad:
        raise BadFloor(str(bad)) from bad
    if floor:
        size, risk = size_of(engine, cfg, name, key)[0], risk_of(engine, cfg, name, key)[0]
        # A floor can reach a cell the work item's size and risk never would, so a broken one must hold this work item alone.
        if raise_to(cell_for(size, risk), floor) != cell_for(size, risk):
            try:
                choose(repo, size, risk=risk, path=Path(repo["path"]).expanduser(), repo_name=name, floor=floor)
            except PipelineError as bad:
                raise BadFloor(f"profile-floor {floor}: {bad}") from bad
    return floor

def begin(engine: Engine, cfg: dict[str, Any], name: str, key: str, override: bool = False, restart: bool = False, below: Run | None = None, floor: str | None = None) -> Run:
    """A floor already read is passed in, or it's read here."""
    repo = for_key(cfg["repos"][name], key)
    source = make_source(name, repo, cfg.get("jira", {}))
    path = Path(repo["path"]).expanduser()
    cell, size, by, risk, rated_by, decided, budget = "", "", "", "", "", "pipeline", 0.0  # the repo's own pipeline takes none of the table
    wants_review, settings = False, {}
    if needs_labels(repo, key) and (why := prepare_source(cfg, name).lacks(f"prep-{key}")):  # before anything is made, and `override` doesn't skip it
        raise Park(f"{key} {why}")
    analysing = prepare_source(cfg, name).analysis(f"prep-{key}")  # the label wins over the repo's own pipeline, as no delivery pipeline ends in a report
    try:
        floor = "" if analysing else floor_of(engine, cfg, name, key) if floor is None else floor
    except BadFloor as bad:
        raise Park(f"{key}: {bad}") from bad
    if analysing:
        size, by = size_of(engine, cfg, name, key)
        cell, settings, pipeline = analysis(size, path, name)
        decided, budget = "workshop", settings.get("max_usd", 0.0)
        for step in pipeline["steps"]:
            if step["id"] != "investigate":
                continue
            if repo.get("analysis_mcp"):
                step["mcp"] = list(repo["analysis_mcp"])
            deny = [tool for server in step.get("mcp", []) for tool in repo.get("analysis_deny", {}).get(server, [])] + list(repo.get("analysis_deny_commands", []))
            if deny:
                step["deny"] = deny
    elif "pipeline" in repo:
        pipeline = work_item_pipeline(name, repo)
        size, by = size_of(engine, cfg, name, key)
        risk, rated_by = risk_of(engine, cfg, name, key)
    else:
        size, by = size_of(engine, cfg, name, key)
        risk, rated_by = risk_of(engine, cfg, name, key)
        cell, settings, pipeline, replaced = choose(repo, size, risk, path, name, floor)
        decided, budget = "repo" if replaced else "workshop", settings.get("max_usd", 0.0)
        wants_review = settings.get("second_ai_review", False)
    if not review_settings(cfg, repo)["copilot"]:  # a repo without Copilot would wait for a review that never comes
        pipeline["steps"] = [step for step in pipeline["steps"] if step["kind"] != "copilot"]
    if below is None and repo.get("stack") and not analysing and (reason := source.guard(key)):
        below = stack_on(engine, repo, name, reason, key)
    base = below.branch if below else repo.get("base", "main")
    try:
        run = engine.start(name, key, path, base, pipeline, source, override, restart, repo.get("commands"), environments=repo.get("environments"), below=below.key if below else "", budget=budget, cell=cell, settings=settings, ladder=settings.get("ladder"))
    except Park as held:
        if not (cell and isinstance(held.__cause__, PipelineError)):
            raise
        raise Park(f"{where_of(cell)}: {held}") from held.__cause__  # a missing prompt may be in a step the cell put in
    if wants_review or "rounds" in settings:
        run.wants_review, run.edit_rounds = wants_review, settings.get("rounds", run.edit_rounds)
        engine.save(run)
    if cfg["repos"][name].get("second_check") and not (cell or analysing):  # a repo's own pipeline has no cell to hold the risk
        run.risk = risk
        engine.save(run)
    engine.store.event(run, "profiled", cell=cell, size=size, sized_by=by, risk=risk, rated_by=rated_by, decided=decided, floor=floor)
    return run

def size_of(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> tuple[str, str]:
    """A work item's size and where it came from: the log from prepare, else its size label, else none."""
    if found := engine.store.sized(name, key):
        return found, "prepare"
    held = prepare_source(cfg, name).size(f"prep-{key}")
    return (held, "label") if held else ("", "default")

def risk_of(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> tuple[str, str]:
    """A work item's risk and where it came from: the log from prepare, else its risk label, else low."""
    if found := engine.store.rated(name, key):
        return found, "prepare"
    held = prepare_source(cfg, name).risk(f"prep-{key}")
    return (held, "label") if held else (RISK, "default")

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

def tag_cell(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> str:
    """The size and risk of a PR's work item, for the telemetry tags of its run alone. It's never `Run.cell`, which decides what the run does."""
    from .without_me import cell_now, pr_work_items  # here, as without_me imports this module

    try:
        _, work_items, began = pr_work_items(engine, cfg, name, url.rstrip("/"))
        return cell_now(engine, cfg, name, work_items, began) if work_items else "no work item"
    except (ToolError, OSError, ValueError, KeyError, TypeError) as why:  # a tag is never worth holding a run back
        print(f"{url}: can't read its work item, so its telemetry has no size or risk: {why}", file=sys.stderr)
        return ""


def fix_ladder(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> tuple[list[str], float]:
    """The effort ladder and budget of the cell of a PR's work item, for a fix of its CI. None where the cell has no ladder, or the PR has no work item workshop can read."""
    from .without_me import pr_work_items  # here, as without_me imports this module

    try:
        _, work_items, cell = pr_work_items(engine, cfg, name, url.rstrip("/"))
        repos = [for_key(cfg["repos"][name], key) for key in work_items]
        if not repos or any("pipeline" in repo for repo in repos):  # a repo's own pipeline takes none of the table
            return [], 0.0
        if not cell:  # no run of workshop's opened it, so each work item's cell is read as a delivery would
            for key in work_items:
                floor = floor_of(engine, cfg, name, key)
                cell = raise_to(raise_to(cell_for(size_of(engine, cfg, name, key)[0], risk_of(engine, cfg, name, key)[0]), floor), cell)
    except (BadFloor, ToolError, OSError, ValueError, KeyError, TypeError) as why:
        print(f"{url}: can't read its work item, so its fix has no effort ladder: {why}", file=sys.stderr)
        return [], 0.0
    cell, settings, _ = cell_of(repos[0], *cell.split("-"))
    if "ladder" not in settings:
        return [], 0.0
    check(cell, settings)
    return settings["ladder"], settings.get("max_usd", 0.0)


def begin_review(engine: Engine, cfg: dict[str, Any], url: str, mode: str = "") -> Run:
    name, number = repo_of(cfg, url)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    settings = review_settings(cfg, repo)
    claimed = (mode or settings["mode"]) == "claimed"
    source = PullRequestSource(path, settings["claim"] if claimed else "none", chat_of(cfg))
    key = f"pr-{number}"
    again = engine.store.exists(name, key) and engine.review_ready(engine.store.load(name, key))
    return engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("review_pipeline", "review"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), tag_cell=tag_cell(engine, cfg, name, url), claimed=claimed)

def begin_independent(engine: Engine, cfg: dict[str, Any], delivery: Run, head: str = "") -> Run:
    """A fresh review of a delivery's draft PR at head. Its work item comes from the delivery's own source, and the run is the delivery's to name."""
    name, number = repo_of(cfg, delivery.pr)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    key = f"rev-{number}"
    delivery.of_reply = bool(delivery.reviewed_by) or not delivery.wants_review
    delivery.reviewed_by, delivery.review_head = key, head  # before the start, so one that fails isn't tried again every tick
    engine.save(delivery)
    if engine.store.exists(name, key):
        engine.replace_review(engine.store.load(name, key))
    source = IndependentSource(path, lambda: _work_item_of(engine.store, cfg, delivery))
    run = engine.start(name, key, path, source.details(key)["baseRefName"], load("second-ai-review", path, name), source, restart=engine.store.exists(name, key), commands=repo.get("commands"), pr=delivery.pr.rstrip("/"), tag_cell=tag_cell(engine, cfg, name, delivery.pr), independent=True)
    engine.store.event(run, "second_ai_review", delivery=delivery.key, pr=delivery.pr)
    return run

def begin_check(engine: Engine, cfg: dict[str, Any], delivery: Run, head: str) -> Run:
    """The second check of one commit of a delivery: a fresh agent, in a checkout of its own, that is refused every push and write to GitHub."""
    name = delivery.repo
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    key = f"check-{delivery.key}"
    if engine.store.exists(name, key) and not engine.store.load(name, key).check_of:
        raise Park(f"The second check of {delivery.key} needs the run name {key}, which another run has.")
    source = CheckSource(path, lambda: _work_item_of(engine.store, cfg, delivery))
    pipeline = load("second-check", path, name)
    run = engine.start(name, key, path, delivery.base, pipeline, source, restart=engine.store.exists(name, key), commands=repo.get("commands"), independent=True, check_of=delivery.key, commit=head)
    engine.store.event(run, "second_ai_review", delivery=delivery.key, pr=delivery.pr)
    return run

def begin_reply(engine: Engine, cfg: dict[str, Any], url: str, found: str = "") -> Run:
    name, number = repo_of(cfg, url)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    key = f"reply-{number}"
    old = engine.store.load(name, key) if engine.store.exists(name, key) else None
    if old and not old.replied:  # nobody has answered what the last review found
        found = found or old.review_findings
    source = ReplySource(path, repo.get("bots", []), found)
    again = old is not None and (engine.review_ready(old) or old.landed == "dropped")
    return engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("reply_pipeline", "reply"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), tag_cell=tag_cell(engine, cfg, name, url), replying=True, review_findings=found)

def begin_fix_ci(engine: Engine, cfg: dict[str, Any], url: str) -> Run:
    name, number = repo_of(cfg, url)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    source = CiSource(path)
    key = f"ci-{number}"
    again = engine.store.exists(name, key) and engine.store.load(name, key).stands == "finished"
    ladder, budget = fix_ladder(engine, cfg, name, url)
    return engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("ci_pipeline", "fix-ci"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), tag_cell=tag_cell(engine, cfg, name, url), fixing=True, ladder=ladder, budget=budget)

def builds_pr(engine: Engine, run: Run, url: str) -> bool:
    """Whether the run builds this PR. A restarted run has no link until `open-pr`, so GitHub is asked by its branch."""
    pr = run.pr
    if not pr and run.branch and pr_key(url).startswith(f"{github_repo(Path(run.repo_path)).lower()}#"):
        pr = engine.tools.find_pr(Path(run.repo_path), run.branch)
    return pr_key(pr) == pr_key(url)

def begin_fix_conflict(engine: Engine, cfg: dict[str, Any], url: str) -> Run:
    """A fix of the PR's clash, refused while the run that opened the PR is at work: docs/how-to/review-a-pr.md, "Keeping a PR green"."""
    name, number = repo_of(cfg, url)
    if own := next((run for run in engine.store.all() if run.stands == "working" and delivers(run) and builds_pr(engine, run, url)), None):
        raise ToolError(f"{own.repo}/{own.key} opened {url} and is at work, so it fixes the clash itself. Try again once that run has finished or stopped.")
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    source = CiSource(path)
    key = f"conflict-{number}"
    again = engine.store.exists(name, key) and engine.store.load(name, key).stands == "finished"
    return engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("conflict_pipeline", "fix-conflict"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), tag_cell=tag_cell(engine, cfg, name, url), fixing=True, resolving=True)

def find_work_item(engine: Engine, cfg: dict[str, Any], work_item: str, create: bool = True) -> tuple[str, str]:
    """The repo and key. A work item's key, or words, which you've just typed, so they become the work item being prepared."""
    first, slash, rest = work_item.partition("/")
    name, key = (first, rest.strip()) if slash and first in cfg["repos"] else ("", work_item.strip())
    if not name:
        if len(cfg["repos"]) != 1:
            raise KeyError(f"say which repo, as repo/key: {', '.join(cfg['repos'])}")
        name = next(iter(cfg["repos"]))
    several = "sources" in cfg["repos"][name]
    if several or not WORK_ITEM_KEY.fullmatch(key):
        work_items = make_source(name, cfg["repos"][name], cfg.get("jira", {}))
        found = listed_key(work_items, key) if isinstance(work_items, MultiSource) else ""
        # An intent file's key is its name, and creating it again would write over it.
        if found:
            key = found
        elif not (isinstance(work_items, MarkdownSource) and work_items.has(key)):
            if not create and needs_labels(cfg["repos"][name]):  # or each try would file another work item, only to hold it
                raise Park("A new work item needs a size and a risk, such as --small --low-risk.")
            title = re.split(r"(?<=[.!?])\s|\n", key, maxsplit=1)[0].rstrip(".!?")[:TITLE]
            key = work_items.create(title, key)
    if engine.store.exists(name, key):
        raise KeyError(f"{key} is already in delivery, so preparing it would change what's being built")
    return name, key

def listed_key(work_items: MultiSource, typed: str) -> str:
    """The key that what you typed stands for in a repo with several sources, or nothing where it's words for a new work item."""
    prefix, colon, bare = typed.partition(":")
    if colon and prefix in work_items.tables and bare and not bare[0].isspace():
        source = work_items.child(prefix)
        if isinstance(source, MarkdownSource) and not source.has(bare):
            raise KeyError(f"no intent file named {bare} in {source.folder}")
        return typed
    if WORK_ITEM_KEY.fullmatch(typed):
        raise KeyError(f"say which source {typed} is in, as {' or '.join(f'{p}:{typed}' for p in work_items.tables)}")
    for prefix in work_items.tables:
        source = work_items.child(prefix)
        if isinstance(source, MarkdownSource) and source.has(typed):
            return work_items.key(prefix, typed)
    return ""

def prepare_source(cfg: dict[str, Any], name: str) -> PrepareSource:
    return PrepareSource(make_source(name, cfg["repos"][name], cfg.get("jira", {})), cfg.get("backlog", {}))

def take_suggestion(engine: Engine, work_item: str) -> tuple[str, str]:
    """The size and risk suggested for a work item, removing what was saved to ask about it."""
    saved = engine.store.read(SIZING)
    used = [asked for asked, entry in saved.items() if entry["ticket"] == work_item]
    if not used:
        return "", ""
    found = [saved.pop(asked) for asked in used]
    engine.store.write(SIZING, saved)
    return found[-1]["size"], found[-1].get("risk", "")  # one saved before risk was rated has none

def begin_prepare(engine: Engine, cfg: dict[str, Any], work_item: str, size: str = "", risk: str = "") -> Run | None:
    """A new work item gets as much preparing as the profile cell of its size and risk says: two talks, one, or none, which goes straight to the queue with no run. A `small` pipeline with nothing before `queue` is none. A work item needs both where `needs_labels` is on. Elsewhere no size is L and no risk is low."""
    name, key = find_work_item(engine, cfg, work_item, create=bool(size and risk))
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    source, prep = prepare_source(cfg, name), f"prep-{key}"
    suggested, suggested_risk = take_suggestion(engine, f"{name}/{key}")
    stages = source.stages(prep)
    queued = source.in_queue(prep)
    new = not stages and not queued
    if (size or risk) and not new:
        flag = {"S": "--small", "M": "--medium", "L": "--large"}[size] if size else f"--{risk}-risk"
        if queued:
            raise Park(f"{key} is already queued, so {flag} changes nothing. Take it out of the queue first, or start it with `workshop start`.")
        raise Park(f"{key} is already past new, so {flag} changes nothing. Prepare it with no size or risk to go on from its stage.")
    if needs_labels(repo, key) and (why := source.lacks(prep, size, risk)):
        raise Park(f"{key} {why}" + (" Give it a size and a risk, such as --small --low-risk." if new else ""))
    chosen, by, rated, rated_by = "", "", "", ""
    talks = stand_in(repo, "large", path, name)  # past new, whatever its size
    if new:
        # All before any label changes, so a refusal writes nothing.
        if being_prepared(engine, name, key):
            raise Park(f"{key} is already being prepared.")
        if reason := source.guard(prep):
            raise Park(f"{key} can't be prepared: {reason}")
        held = "" if size else source.size(prep)
        chosen, by = size or held or "L", "you" if size else "label" if held else "default"
        held = "" if risk else source.risk(prep)
        rated, rated_by = risk or held or RISK, "you" if risk else "label" if held else "default"
        talks = preparing(repo, chosen, rated, path, name)
    pipeline = None if talks == "none" else load(talks, path, name)  # before the label, as a broken file stops here
    if pipeline:
        can_prepare(talks, pipeline, path, name)
    if new and talks == "small" and pipeline["steps"][0]["id"] == "queue":
        pipeline = None
    if pipeline is None:
        from .without_me import queue_refusal  # it imports this file

        if why := queue_refusal(engine, cfg, name, key, size, risk):
            raise Park(why)
    if new:
        source.set_size(prep, chosen)
        source.set_risk(prep, rated)
        engine.store.note(name, prep, "sized", size=chosen, by=by, suggested=suggested)
        engine.store.note(name, prep, "rated", risk=rated, by=rated_by, suggested=suggested_risk)
    if pipeline is None:
        try:
            if chosen == "S":
                source.fill_small_estimate(prep)  # a move can need it
            source.move(prep, "designed")
            try:
                source.enqueue(prep)
            except Exception:
                source.dequeue(prep)  # it labels before it moves, and a queued work item isn't asked its size
                raise
        except ToolError as refused:
            if not re.search(r"\(400\):.* is required", str(refused)):  # how jira_open words a refusal over a required field
                raise
            raise ToolError(f"{refused} Fill the field it names on {key}, then `workshop prepare {name}/{key}` moves it again.") from refused
        source.sign(prep, "designed")  # last, so a move that fails leaves a work item you can size again
        print(f"{name}/{key} needs no talk, so it's queued. Delivery's tasks step plans it.")
        return None
    # One stage at a time, whichever the work item has reached, so each talk can wait for its moment. Past the last, you want to go again.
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
    source = SweepSource(make_source(name, repo, cfg.get("jira", {})), sweep, [], repo.get("sweep_into", ""), cfg.get("backlog", {}))
    entry["last"] = engine.clock()  # before it starts, so one that can't doesn't try again every tick
    engine.store.write(SWEEPS, seen)
    key = f"sweep-{sweep}-{time.strftime('%Y%m%d', time.gmtime(engine.clock()))}"
    # A second one the same day takes the finished one's key.
    return engine.start(name, key, Path(repo["path"]).expanduser(), repo.get("base", "main"), load(f"sweep-{sweep}", Path(repo["path"]).expanduser(), name), source, restart=engine.store.exists(name, key), commands=repo.get("commands"), sweeping=sweep)

def being_prepared(engine: Engine, name: str, key: str) -> bool:
    prep = f"prep-{key}"
    return engine.store.exists(name, prep) and not engine.store.load(name, prep).landed

def stack_on(engine: Engine, repo: dict[str, Any], name: str, reason: str, key: str = "") -> Run | None:
    """The run a blocked work item can start on top of: its one blocker's, with a PR open, in a repo that stacks."""
    blocker = re.fullmatch(r"blocked by #?([\w.-]+)\.", reason)
    if not repo.get("stack") or not blocker:
        return None
    # A source names a blocker by its own key, and in a repo with several the run's key has the blocked work item's prefix.
    found = f"{key.partition(':')[0]}:{blocker[1]}" if "sources" in repo else blocker[1]
    if not engine.store.exists(name, found):
        return None
    below = engine.store.load(name, found)
    if not below.pr or below.landed or below.merged_by or below.on_a_pr:
        return None
    depth = 1 + sum(1 for _ in engine.store.stacked_on(below))
    return below if depth < STACK_DEPTH else None

def running(engine: Engine) -> list[Run]:
    return [r for r in engine.store.all() if r.stands == "working" and not r.preparing and not r.wake_at and not r.queued_at and not r.your_turn]  # a talk waits on you, so it takes no slot

def work_of(cfg: dict[str, Any]) -> Work:
    """Your hours, which any wait on you is counted in."""
    return hours_of(cfg.get("throttle", {}))

def read_limits(engine: Engine) -> None:
    engine.throttle.update(engine.tools.claude_usage())

def your_pile(engine: Engine, cfg: dict[str, Any]) -> str:
    limit = cfg.get("max_waiting", 0)
    return full_pile(engine.store.all(), engine.store.read(SNAPSHOT).get("prs", {}).get("items", []), limit, Standing.settled_in(engine.store, time.time(), cfg.get("done_hours", DONE_HOURS))) if limit else ""

def load_held(cfg: dict[str, Any]) -> str:
    """Why nothing new starts, if the machine's load over the last minute is above `max_load`."""
    if not (limit := cfg.get("max_load", 0)) or (load := os.getloadavg()[0]) <= limit:
        return ""
    return f"The load on this machine is {load:.1f}, above max_load of {limit}."

def set_room(engine: Engine, cfg: dict[str, Any]) -> None:
    engine.full = lambda: len(running(engine)) >= cfg.get("max_active", 2)

    def check_waits(run: Run) -> str:
        from .features import second_check  # here, as it imports this file

        return second_check.waits_for(engine, cfg, run)

    engine.check_waits = check_waits

def no_room(engine: Engine, cfg: dict[str, Any]) -> bool:
    active = running(engine)
    return len(active) >= cfg.get("max_active", 2) or bool(engine.throttle.hold_new(len(active)) or your_pile(engine, cfg) or load_held(cfg))

def open_prs_held(engine: Engine, cfg: dict[str, Any], name: str) -> str:
    """Why the repo starts no new work item, if its open PRs are at max_open_prs. From the run files, so it costs no calls."""
    if not (limit := cfg["repos"][name].get("max_open_prs", 0)):
        return ""
    count = sum(bool(r.repo == name and r.pr and not r.on_a_pr and not r.landed and not r.merged_by) for r in engine.store.all())
    return f"{count} open PRs, at max_open_prs" if count >= limit else ""

def overlap_held(engine: Engine, cfg: dict[str, Any], name: str, key: str, below: Run | None, left_out: list[dict[str, str]] | None = None) -> str:
    """Why a work item waits, if a started delivery in its repo counts a part it plans to change. The runs below it in its stack hold nothing, as it builds on them."""
    until = cfg["repos"][name].get("overlap_waits_for", "pr")
    if not (runs := holding(engine.store, name, until, engine.tools)) or not (ours := workstreams.talked(engine.store, name, key)):
        return ""
    under = {below.key, *(layer.key for layer in engine.store.stacked_on(below))} if below else set()
    hits = list(sharing(engine.store, engine.tools, runs, ours, under, engine.clock(), never_holds(cfg, name)))
    if not (found := [hit for hit in hits if not hit.left_out]):
        if left_out is not None:
            note_left_out(left_out, hits)
        return ""

    def first(work_item: str) -> bool:
        return has_priority(engine.store, lambda: make_source(name, cfg["repos"][name], cfg.get("jira", {})), name, work_item, engine.clock())

    if first(key):
        return ""
    hit = next((hit for hit in found if first(hit.run.key)), found[0])
    return waits_reason(hit, until, first(hit.run.key))


def never_holds(cfg: dict[str, Any], name: str) -> list[str]:
    return cfg.get("repos", {}).get(name, {}).get("never_holds", [])

def queue_held(cfg: dict[str, Any]) -> dict[str, str]:
    """Makes the move q makes, for a work item labelled in Jira itself. One it can't move says why under status."""
    stuck: dict[str, str] = {}
    for name, repo in cfg["repos"].items():
        source = make_source(name, repo, cfg.get("jira", {}))
        for key in source.held() if hasattr(source, "held") else []:
            try:
                source.move(key, "queued")
                print(f"{name}: moved {key} out of a status the timer skips")
            except STOPS as failed:
                stuck[f"{name}/{key}"] = f"Queued, but held in a status the timer skips: {failed}"
        stuck |= {f"{name}/{prefix}": why for prefix, why in failures(source).items()}
    return stuck

def save_skipped(skipped: dict[str, str]) -> None:
    (state_root() / "skipped.json").write_text(json.dumps(skipped, indent=2), encoding="utf-8")

CODE = Path(__file__).resolve().parents[3]
MOVED = "Workshop was updated while this waited, so it did nothing. Run it again."


def code_commit() -> str:
    return subprocess.run(["git", "-C", str(CODE), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


STARTED = code_commit()


QUEUE = "queue"
HOLDER = "lock.holder"
TICK_WAIT = 180  # seconds the tick waits its turn, as the next tick starts 5 minutes later
HOLDING: list["Turn"] = []  # the turns whose work is running, innermost last

class Turn:
    """One command's place in the line for the lock. The line is the files in queue/, oldest name first, each flocked by the process that waits.

    A killed process frees its file at once, so the next to look finds it unlocked and removes it. The lock file itself is still the one flock."""

    def __init__(self, root: Path, what: str = "") -> None:
        self.root, self.what = root, what
        self.lock: Any = None
        self.place: Path | None = None
        self.mine: Any = None

    def take(self, patience: float = 0, say: Callable[[str], None] | None = None, saving: bool = False, waiting: Callable[[], None] | None = None) -> bool:
        """Without patience it never goes ahead of one waiting. With it, it waits its turn, and says who holds the lock once. Where the code on disk changed since this started, it lets go and says no: a tick or an update ran meanwhile, and the next run picks the work up with the new code. A save of an act already done (`saving`) runs whatever the code. `waiting` is called at each look that finds the lock taken."""
        deadline = time.monotonic() + patience
        if patience:
            self._join()
        told = False
        try:
            while True:
                if self._first() and self._try():
                    if not saving and code_commit() != STARTED:
                        self.release()
                        return False
                    return True
                if patience and not told and say:
                    told = True
                    say(busy(self.root))
                if waiting:
                    waiting()
                if time.monotonic() >= deadline:
                    return False  # another tick has this, or this one waited long enough
                time.sleep(0.2)
        finally:
            self._leave()

    def release(self) -> None:
        if self.lock:
            if (held := holder(self.root)) and held["pid"] == os.getpid():
                (self.root / HOLDER).unlink(missing_ok=True)
            self.lock.close()  # the flock goes with it
            self.lock = None

    def _join(self) -> None:
        queue = self.root / QUEUE
        queue.mkdir(exist_ok=True)
        waiting = queue / f".{os.getpid()}-{time.time_ns()}"  # hidden until it is flocked, so none takes it for dead
        self.mine = waiting.open("w")
        fcntl.flock(self.mine, fcntl.LOCK_EX)
        self.place = queue / f"{time.time_ns():020d}-{os.getpid()}"
        waiting.rename(self.place)

    def _leave(self) -> None:
        if self.place:
            self.place.unlink(missing_ok=True)
            self.place = None
        if self.mine:
            self.mine.close()
            self.mine = None

    def _first(self) -> bool:
        """Whether none ahead is alive. An entry that can be flocked belongs to a process that has gone."""
        for entry in sorted((self.root / QUEUE).glob("[0-9]*")):
            if entry == self.place:
                return True
            try:
                with entry.open("w") as ahead:
                    fcntl.flock(ahead, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    entry.unlink(missing_ok=True)
            except BlockingIOError:
                return False
            except FileNotFoundError:
                continue
        return self.place is None  # no line to join

    def _try(self) -> bool:
        lock = (self.root / "lock").open("w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            return False
        self.lock = lock
        (self.root / HOLDER).write_text(json.dumps({"pid": os.getpid(), "what": self.what, "since": time.time()}), encoding="utf-8")
        return True

def holder(root: Path) -> dict[str, Any]:
    """Who holds the lock, from its note. Empty where there's none, or the process on it has gone."""
    try:
        held = json.loads((root / HOLDER).read_text(encoding="utf-8"))
        os.kill(held["pid"], 0)
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return held if isinstance(held, dict) else {}

def done() -> str:
    return f"Workshop stayed busy for {PATIENCE // 60} minutes. The act is done and only its record is missing. Check the run on the board and on GitHub before you do it again."

def busy(root: Path) -> str:
    """What a command that waits says: who holds the lock, and for how long, where that is known."""
    if not (held := holder(root)):
        return "Workshop is busy."
    doing = f" for {held['what']}" if held.get("what") else ""
    return f"Workshop is busy: the lock has been held{doing} for {max(0, int(time.time() - held.get('since', time.time())))}s."

def locked(root: Path, work: Callable[[], None], patience: float = 0, what: str = "", say: Callable[[str], None] | None = None, saving: bool = False) -> bool:
    turn = Turn(root, what)
    if not turn.take(patience, say, saving):
        return False
    HOLDING.append(turn)
    try:
        work()
    finally:
        HOLDING.pop()
        turn.release()
    return True

@contextmanager
def unlocked() -> Iterator[None]:
    """Lets go of the lock for a wait, and takes its turn for it again after. What was read before the wait is read again after it."""
    if not HOLDING:
        yield
        return
    turn = HOLDING[-1]
    turn.release()
    try:
        yield
    finally:
        if not turn.take(PATIENCE, saving=True):
            raise ToolError(f"{done()} {busy(turn.root)}")

def waited(root: Path, work: Callable[[], None], what: str = "", saving: bool = False) -> None:
    """For what a person asks for, which no later tick would pick up, so it waits its turn rather than give up. `saving` is for the record of an act already done, which must run whatever the code."""
    if not locked(root, work, PATIENCE, what, lambda said: print(f"{said} This runs in its turn.", file=sys.stderr, flush=True), saving=saving):
        if saving:
            raise ToolError(f"{done()} {busy(root)}")
        if code_commit() != STARTED:
            raise ToolError(MOVED)
        raise ToolError(f"Workshop stayed busy for {PATIENCE // 60} minutes, so nothing happened. {busy(root)}")
