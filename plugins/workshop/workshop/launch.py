"""What the command line and the tick both use: the config, the run lock, and starting a run."""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, NamedTuple, cast

from . import autoapprove, rating, workstreams
from .backlog import SNAPSHOT, github_repo
from .boardview import DONE_HOURS, Standing, Work, full_pile
from .chat import Chat
from .engine import STOPS, SWEEPS, Engine, Park
from .engine_base import holding, waits_for
from .keep import WATCH_DAYS
from .pipeline import PipelineError, config_path, load, state_root, whole
from .profiles import analysis, cell_for, choose, floor_in, preparing, raise_to, where_of
from .rating import ReadsPaused, Unrated
from .shell import ToolError
from .sources import CLAIMS, CiSource, EditableSource, IndependentSource, Item, MarkdownSource, MultiSource, PrepareSource, PullRequestSource, ReplySource, Source, SweepSource, Ticket, bad_sources, failures, for_key, make_source
from .store import SIZING, UNRATED, Run, Store, now
from .throttle import hours_of
from .tools import Tools


PATIENCE = 15 * 60  # seconds a person's command waits its turn, as what you ask for no later tick picks up

TICKET_KEY = re.compile(r"\d+|[A-Z][A-Z0-9]*-\d+")

TITLE = 72

OVERLAP_WAITS = ("merge", "pr")  # what a ticket waits for when a started run plans to change one of its files
STACK_DEPTH = 5  # layers at most: more needs a new plan, not another layer
ACTS = ("fix", "merge", "resume", "tickets")  # the chores `[lead] act` may hand the lead

def config() -> dict[str, Any]:
    return tomllib.loads(config_path().read_text(encoding="utf-8"))

def review_settings(cfg: dict[str, Any], repo: dict[str, Any]) -> dict[str, str]:
    """Yours, and a repo's can differ. The defaults assume nothing about how a team claims reviews."""
    found = {"mode": "silent", "claim": "none", "after_post": "none", "block_failing_ci": False, "copilot": False} | cfg.get("review", {}) | repo.get("review", {})
    if found["mode"] not in ("silent", "claimed") or found["claim"] not in CLAIMS or found["after_post"] not in ("none", "chat-reply"):
        raise KeyError(f"[review] takes mode silent or claimed, claim {', '.join(CLAIMS)}, and after_post none or chat-reply")
    if "chat" in (found["claim"].split("-")[0], found["after_post"].split("-")[0]) and "chat" not in cfg:
        raise KeyError("a chat claim or reply needs a [chat] table")
    return found

def _token(cfg: dict[str, Any], key: str) -> str:
    github = cfg.get("github", {})
    if not isinstance(github, dict):
        raise ValueError("github must be a table")
    if key not in github:
        return ""
    named = github[key]
    if not isinstance(named, str) or not (path := Path(named).expanduser()).is_absolute():
        raise ValueError(f"github.{key} must be a full path, or one from ~")
    try:
        found = path.read_text(encoding="utf-8").split()
    except UnicodeError:
        raise ValueError(f"github.{key}: {path} isn't text") from None
    except OSError as failed:
        raise ValueError(f"github.{key}: can't read {path}: {failed.strerror}") from None
    if len(found) != 1:
        raise ValueError(f"github.{key}: {path} must hold one token and nothing else")
    return found[0]


def agent_token(cfg: dict[str, Any]) -> str:
    """The token builders get as GH_TOKEN, or "" with none set. One that's set and can't be read raises, as agents would quietly get your login instead."""
    return _token(cfg, "agent_token_file")


def read_only_token(cfg: dict[str, Any]) -> str:
    """The token steps that only read get as GH_TOKEN, or "" with none set. Raises like agent_token."""
    return _token(cfg, "read_only_token_file")


def lead_token(cfg: dict[str, Any]) -> str:
    """The token the Lead tab and workstream leads get as GH_TOKEN, or "" with none set. Raises like agent_token."""
    return _token(cfg, "lead_token_file")


def chat_of(cfg: dict[str, Any]) -> Chat | None:
    return Chat(cfg["chat"], Store(state_root()), Tools(agent_token(cfg), read_only_token(cfg)).claude) if "chat" in cfg else None

def _gone(run: Run) -> Ticket:
    raise KeyError(f"{run.key} has no delivery run to read the ticket from")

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
            delivery = next((r for r in Store(state_root()).all() if r.repo == run.repo and r.reviewed_by == run.key), None)
            return IndependentSource(path, lambda: make_source(run.repo, for_key(repo, delivery.key), cfg.get("jira", {})).get(delivery.key) if delivery else _gone(run))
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
    key = source.hand_on_new(run.key, "", title, "\n".join(lines).strip(), rate=rating.for_filing(engine, run.repo, run.key), **fields)
    engine.store.event(run, "follow_up_filed", ticket=key)
    return key

def budget_for(cfg: dict[str, Any]) -> Callable[[Run], float]:
    """A repo's max_usd beats the top level's, and 0 turns it off. Where neither is set, the run's profile cell gives one. A run whose repo has left the config has none."""

    def find(run: Run) -> float:
        repo = cfg.get("repos", {}).get(run.repo)
        return 0 if repo is None else repo.get("max_usd", cfg.get("max_usd", run.cell_usd))

    return find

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

QUARANTINE_AFTER = 3  # failed runs of a ticket in a row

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
        if repo.get("overlap_waits_for", "merge") not in OVERLAP_WAITS:
            return f"repos.{name}.overlap_waits_for must be \"merge\" or \"pr\""
    return ""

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
    return lambda run: cfg.get("repos", {}).get(run.repo, {}).get("overlap_waits_for", "merge")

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
        for step, command in commands.items():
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
    name = lead.get("name", "Lead")
    if not (isinstance(name, str) and name.strip()):
        return "lead.name must be text, and not blank"
    act = lead.get("act", [])
    if not isinstance(act, list) or not all(isinstance(word, str) for word in act) or set(act) - set(ACTS):
        return f"lead.act must be a list of words from {', '.join(ACTS)}"
    return ""

def acts_of(cfg: dict[str, Any]) -> frozenset[str]:
    """The chores the lead does on its own, from `[lead] act`."""
    return frozenset(cfg.get("lead", {}).get("act", []))

def bad_repo_sources(cfg: dict[str, Any]) -> str:
    """Checked at startup, as bad_commands is."""
    return next((wrong for name, repo in cfg.get("repos", {}).items() if (wrong := bad_sources(name, repo))), "")

def ticket_pipeline(name: str, repo: dict[str, Any]) -> dict[str, Any]:
    return load(repo.get("pipeline", "ticket"), Path(repo["path"]).expanduser(), name)

class BadFloor(Park):
    """A ticket's profile floor can't be used, so the ticket is held unclaimed."""

def floor_of(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> str:
    """The floor the ticket's description asks for, read without its comments, so only those who can edit it set one. A repo's own pipeline has none."""
    repo = for_key(cfg["repos"][name], key)
    if "pipeline" in repo:
        return ""
    source = cast(EditableSource, make_source(name, repo, cfg.get("jira", {})))
    try:
        floor = floor_in(source.body(key))
    except PipelineError as bad:
        raise BadFloor(str(bad)) from bad
    if floor:
        found = rate(engine, cfg, name, key)
        size, risk = found.size, found.risk
        # A floor can reach a cell the ticket's size and risk never would, so a broken one must hold this ticket alone.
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
    cell, decided, budget = "", "pipeline", 0.0  # the repo's own pipeline takes none of the table
    wants_review = False

    def placed(below: Run | None) -> tuple[bool, Run | None, str]:
        analysing = prepare_source(cfg, name).analysis(f"prep-{key}")  # the label wins over the repo's own pipeline, as no delivery pipeline ends in a report
        if below is None and repo.get("stack") and not analysing and (reason := source.guard(key)):
            below = stack_on(engine, repo, name, reason, key)
        return analysing, below, below.branch if below else repo.get("base", "main")

    analysing, below, base = placed(below)
    engine.refuse(name, key, path, source, override, restart, below.key if below else "")  # before the read, which costs money
    rated = rate(engine, cfg, name, key)
    size, risk = rated.size, rated.risk
    if rated.read:  # the lock was let go, so a blocker can have merged
        analysing, below, base = placed(None)
    try:
        floor = "" if analysing else floor_of(engine, cfg, name, key) if floor is None else floor
    except BadFloor as bad:
        raise Park(f"{key}: {bad}") from bad
    if analysing:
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
        pipeline = ticket_pipeline(name, repo)
    else:
        cell, settings, pipeline, replaced = choose(repo, size, risk, path, name, floor)
        decided, budget = "repo" if replaced else "workshop", settings.get("max_usd", 0.0)
        wants_review = settings.get("independent_review", False)
    if not review_settings(cfg, repo)["copilot"]:  # a repo without Copilot would wait for a review that never comes
        pipeline["steps"] = [step for step in pipeline["steps"] if step["kind"] != "copilot"]
    try:
        run = engine.start(name, key, path, base, pipeline, source, override, restart, repo.get("commands"), environments=repo.get("environments"), below=below.key if below else "", budget=budget, cell=cell)
    except Park as parked:
        if not (cell and isinstance(parked.__cause__, PipelineError)):
            raise
        raise Park(f"{where_of(cell)}: {parked}") from parked.__cause__  # a missing prompt may be in a step the cell put in
    if wants_review:
        run.wants_review = True
        engine.save(run)
    engine.store.event(run, "profiled", cell=cell, size=size, sized_by=rated.sized_by, risk=risk, rated_by=rated.rated_by, decided=decided, floor=floor)
    return run

class Rating(NamedTuple):
    size: str
    sized_by: str  # `prepare` where you chose it, `ai` or `label`
    risk: str
    rated_by: str
    read: bool  # whether it took a read, during which the lock was let go


READ_AGAIN = 3600  # seconds before the tick pays for a failed read again
READ_PAUSE = 600  # seconds the tick reads no ticket after a failed read, as the model is often down for all of them


def size_of(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> tuple[str, str]:
    """A ticket's size and who gave it: your choice at prepare, else its label, else neither."""
    return _rating_of(engine, cfg, name, key, "size", "sized")


def risk_of(engine: Engine, cfg: dict[str, Any], name: str, key: str) -> tuple[str, str]:
    """A ticket's risk and who gave it, as size_of."""
    return _rating_of(engine, cfg, name, key, "risk", "rated")


def _rating_of(engine: Engine, cfg: dict[str, Any], name: str, key: str, kind: str, event: str) -> tuple[str, str]:
    last = engine.store.logged(name, key, event)
    if last.get("by") == "you":  # your choice beats a label, which others can change
        return last[kind], "prepare"
    source, prep = prepare_source(cfg, name), f"prep-{key}"
    if found := source.sizes(prep) if kind == "size" else source.risks(prep):
        return found[0], "ai" if last.get("by") == "ai" and last[kind] == found[0] else "label"
    if last.get("by") == "ai" and not source.holds_labels(prep):
        return last[kind], "ai"
    return "", ""


def rate(engine: Engine, cfg: dict[str, Any], name: str, key: str, given: dict[str, str] | None = None, patient: bool = False) -> Rating:
    """The size and risk a ticket starts with, reading and labelling what it lacks. A failed read, or two labels of a kind, raises Unrated. `given` is what your flags chose, which the caller writes. With `patient`, a read that failed lately isn't tried again."""
    source, prep, ref, given = prepare_source(cfg, name), f"prep-{key}", f"{name}/{key}", given or {}
    kinds = {"size": (size_of, source.sizes, source.add_size), "risk": (risk_of, source.risks, source.add_risk)}
    values, by = dict(given), dict.fromkeys(given, "prepare")
    asked = False

    def held_once(kind: str) -> list[str]:
        if len(found := kinds[kind][1](prep)) > 1:
            raise Unrated(f"{key} has two {kind} labels, {' and '.join(found)}. Remove one.")
        return found

    try:
        for kind, (of, _, add) in kinds.items():
            if kind not in given:
                found = held_once(kind)
                values[kind], by[kind] = of(engine, cfg, name, key)
                if by[kind] == "prepare" and not found:
                    add(prep, values[kind])
        if missing := [kind for kind in kinds if not values[kind]]:
            saved = engine.store.read(UNRATED)
            own = saved.get(ref, {})
            if patient and engine.clock() < own.get("retry_at", 0):
                raise Unrated(f"{key} has no {' or '.join(missing)}: {own['failed']}", missing=tuple(missing))
            if patient and reads_paused(engine, saved):
                raise ReadsPaused(PAUSED)
            try:
                ticket = source.get(prep)
                asked = True
                try:
                    with unlocked(f"Workshop stayed busy for {PATIENCE // 60} minutes after reading {key}, so it didn't start."):
                        answers = {kind: rating.read(engine, name, key, prep, kind, ticket) for kind in missing}
                finally:
                    engine.tools.cool()  # what was read before the model ran is old, whether or not it answered
                for kind in missing:
                    of, _, add = kinds[kind]
                    held_once(kind)
                    values[kind], by[kind] = of(engine, cfg, name, key)
                    if values[kind]:
                        continue
                    add(prep, answers[kind])
                    if kind == "size":
                        engine.store.note(name, prep, "sized", size=answers[kind], by="ai", suggested="")
                    else:
                        engine.store.note(name, prep, "rated", risk=answers[kind], by="ai", suggested="")
                    values[kind], by[kind] = answers[kind], "ai"
            except LockLost:
                raise  # not a failed read, and unrated.json is not ours to write
            except STOPS as failed:
                again = max(engine.clock() + READ_AGAIN, getattr(failed, "resets", 0))
                paused_until = max(engine.clock() + READ_PAUSE, getattr(failed, "resets", 0))
                raise Unrated(f"{key} has no {' or '.join(missing)}: {failed}", again, str(failed), paused_until, tuple(missing)) from failed
    except ReadsPaused:
        raise
    except Unrated as unrated:
        unrated.after_read = asked
        saved = engine.store.read(UNRATED)
        old = saved.get(ref, {})
        entry = {"why": str(unrated), "since": old.get("since") or now(), "retry_at": unrated.retry_at or old.get("retry_at", 0), "failed": unrated.failed or old.get("failed", ""), "paused_until": unrated.paused_until or old.get("paused_until", 0), "missing": unrated.missing, "queued": patient or old.get("queued", False)}
        if entry != old:
            engine.store.write(UNRATED, saved | {ref: entry})
        raise
    forget_unrated(engine, ref)
    return Rating(values["size"], by["size"], values["risk"], by["risk"], bool(missing))


PAUSED = "Waits to be rated, as another ticket's read just failed."


def reads_paused(engine: Engine, rows: dict[str, Any]) -> bool:
    return any(engine.clock() < row.get("paused_until", 0) for row in rows.values())


def still_waits(engine: Engine, cfg: dict[str, Any], name: str, key: str, listing: Callable[[], dict[str, Item]]) -> str:
    """Why the tick leaves a ticket alone without asking the tracker about it, or nothing. `listing` is one call for the whole repo, so a label set by hand is still seen."""
    if not (rows := engine.store.read(UNRATED)):
        return ""
    own = rows.get(f"{name}/{key}", {})
    waiting = engine.clock() < own.get("retry_at", 0)
    if not (waiting or reads_paused(engine, rows)):
        return ""
    source, why = prepare_source(cfg, name), own["why"] if waiting else PAUSED
    if not source.holds_labels(f"prep-{key}"):
        return own["why"] if waiting else ""
    if (item := listing().get(key)) is None:
        return ""
    held = source.held_in(item.labels)
    missing = [kind for kind, event in (("size", "sized"), ("risk", "rated")) if not held[kind] and engine.store.logged(name, key, event).get("by") != "you"]  # one chosen at prepare needs no read
    changed = waiting and missing != own.get("missing")  # `rate` then says what is wrong today, with no read
    return "" if not missing or changed or any(len(found) > 1 for found in held.values()) else why


def forget_unrated(engine: Engine, ref: str) -> None:
    saved = engine.store.read(UNRATED)
    if saved.pop(ref, None) is not None:
        engine.store.write(UNRATED, saved)


def carry_rating(engine: Engine, run: Run) -> None:
    """Logs a run on a PR under the size and risk of the delivery that opened it, where there is one."""
    delivery = next((r for r in engine.store.all() if r.repo == run.repo and r.pr == run.pr and not r.on_a_pr), None)
    last = next((e for e in reversed(engine.store.events(delivery)) if e["type"] == "profiled"), {}) if delivery else {}
    if last.get("size") and last.get("risk"):
        engine.store.event(run, "profiled", cell="", size=last["size"], sized_by=last["sized_by"], risk=last["risk"], rated_by=last["rated_by"], decided="pipeline", floor="")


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

def begin_review(engine: Engine, cfg: dict[str, Any], url: str, mode: str = "") -> Run:
    name, number = repo_of(cfg, url)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    settings = review_settings(cfg, repo)
    claimed = (mode or settings["mode"]) == "claimed"
    source = PullRequestSource(path, settings["claim"] if claimed else "none", chat_of(cfg))
    key = f"pr-{number}"
    again = engine.store.exists(name, key) and engine.review_ready(engine.store.load(name, key))
    run = engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("review_pipeline", "review"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), claimed=claimed)
    carry_rating(engine, run)
    return run

def begin_independent(engine: Engine, cfg: dict[str, Any], delivery: Run) -> Run:
    """The one fresh review of a delivery's draft PR. Its ticket comes from the delivery's own source, and the run is the delivery's to name."""
    name, number = repo_of(cfg, delivery.pr)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    key = f"rev-{number}"
    delivery.reviewed_by = key  # before the start, so one that fails isn't tried again every tick
    engine.save(delivery)
    source = IndependentSource(path, lambda: make_source(name, for_key(repo, delivery.key), cfg.get("jira", {})).get(delivery.key))
    run = engine.start(name, key, path, source.details(key)["baseRefName"], load("independent-review", path, name), source, restart=engine.store.exists(name, key), commands=repo.get("commands"), pr=delivery.pr.rstrip("/"), independent=True)
    engine.store.event(run, "independent_review", delivery=delivery.key, pr=delivery.pr)
    carry_rating(engine, run)
    return run

def begin_reply(engine: Engine, cfg: dict[str, Any], url: str, found: str = "") -> Run:
    name, number = repo_of(cfg, url)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    source = ReplySource(path, repo.get("bots", []), found)
    key = f"reply-{number}"
    old = engine.store.load(name, key) if engine.store.exists(name, key) else None
    again = old is not None and (engine.review_ready(old) or old.landed == "dropped")
    run = engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("reply_pipeline", "reply"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), replying=True)
    carry_rating(engine, run)
    return run

def begin_fix_ci(engine: Engine, cfg: dict[str, Any], url: str) -> Run:
    name, number = repo_of(cfg, url)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    source = CiSource(path)
    key = f"ci-{number}"
    again = engine.store.exists(name, key) and engine.store.load(name, key).status == "done"
    run = engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("ci_pipeline", "fix-ci"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), fixing=True)
    carry_rating(engine, run)
    return run

def begin_fix_conflict(engine: Engine, cfg: dict[str, Any], url: str) -> Run:
    name, number = repo_of(cfg, url)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    source = CiSource(path)
    key = f"conflict-{number}"
    again = engine.store.exists(name, key) and engine.store.load(name, key).status == "done"
    run = engine.start(name, key, path, source.details(key)["baseRefName"], load(repo.get("conflict_pipeline", "fix-conflict"), path, name), source, restart=again, commands=repo.get("commands"), pr=url.rstrip("/"), fixing=True, resolving=True)
    carry_rating(engine, run)
    return run

def find_ticket(engine: Engine, cfg: dict[str, Any], ticket: str) -> tuple[str, str]:
    """The repo and key. A ticket's key, or words, which you've just typed, so they become the ticket being prepared."""
    first, slash, rest = ticket.partition("/")
    name, key = (first, rest.strip()) if slash and first in cfg["repos"] else ("", ticket.strip())
    if not name:
        if len(cfg["repos"]) != 1:
            raise KeyError(f"say which repo, as repo/key: {', '.join(cfg['repos'])}")
        name = next(iter(cfg["repos"]))
    several = "sources" in cfg["repos"][name]
    if several or not TICKET_KEY.fullmatch(key):
        tickets = make_source(name, cfg["repos"][name], cfg.get("jira", {}))
        found = listed_key(tickets, key) if isinstance(tickets, MultiSource) else ""
        # An intent file's key is its name, and creating it again would write over it.
        if found:
            key = found
        elif not (isinstance(tickets, MarkdownSource) and tickets.has(key)):
            title = re.split(r"(?<=[.!?])\s|\n", key, maxsplit=1)[0].rstrip(".!?")[:TITLE]
            key = tickets.create(title, key)
    not_in_delivery(engine, name, key)
    return name, key

def not_in_delivery(engine: Engine, name: str, key: str) -> None:
    if engine.store.exists(name, key):
        raise KeyError(f"{key} is already in delivery, so preparing it would change what's being built")

def listed_key(tickets: MultiSource, typed: str) -> str:
    """The key that what you typed stands for in a repo with several sources, or nothing where it's words for a new ticket."""
    prefix, colon, bare = typed.partition(":")
    if colon and prefix in tickets.tables and bare and not bare[0].isspace():
        source = tickets.child(prefix)
        if isinstance(source, MarkdownSource) and not source.has(bare):
            raise KeyError(f"no intent file named {bare} in {source.folder}")
        return typed
    if TICKET_KEY.fullmatch(typed):
        raise KeyError(f"say which source {typed} is in, as {' or '.join(f'{p}:{typed}' for p in tickets.tables)}")
    for prefix in tickets.tables:
        source = tickets.child(prefix)
        if isinstance(source, MarkdownSource) and source.has(typed):
            return tickets.key(prefix, typed)
    return ""

def prepare_source(cfg: dict[str, Any], name: str) -> PrepareSource:
    return PrepareSource(make_source(name, cfg["repos"][name], cfg.get("jira", {})), cfg.get("backlog", {}))

def take_suggestion(engine: Engine, ticket: str) -> tuple[str, str]:
    """The size and risk suggested for a ticket, removing what was saved to ask about it."""
    saved = engine.store.read(SIZING)
    used = [asked for asked, entry in saved.items() if entry["ticket"] == ticket]
    if not used:
        return "", ""
    found = [saved.pop(asked) for asked in used]
    engine.store.write(SIZING, saved)
    return found[-1]["size"], found[-1].get("risk", "")  # one saved before risk was rated has none

def begin_prepare(engine: Engine, cfg: dict[str, Any], ticket: str, size: str = "", risk: str = "") -> Run | None:
    """A new ticket gets as much preparing as the profile cell of its size and risk says: two talks, one, or none, which goes straight to the queue with no run. A size or risk you don't give comes from its label, else a read."""
    name, key = find_ticket(engine, cfg, ticket)
    repo = cfg["repos"][name]
    path = Path(repo["path"]).expanduser()
    source, prep = prepare_source(cfg, name), f"prep-{key}"
    suggested, suggested_risk = take_suggestion(engine, f"{name}/{key}")
    talks = repo.get("prepare_pipeline", "prepare")  # past new, whatever its size

    def checked() -> tuple[list[str], bool]:
        stages, queued = source.stages(prep), source.in_queue(prep)
        new = not stages and not queued
        if (size or risk) and not new:
            flag = {"S": "--small", "M": "--medium", "L": "--large"}[size] if size else f"--{risk}-risk"
            if queued:
                raise Park(f"{key} is already queued, so {flag} changes nothing. Take it out of the queue first, or start it with `workshop start`.")
            raise Park(f"{key} is already past new, so {flag} changes nothing. Prepare it with no size or risk to go on from its stage.")
        not_in_delivery(engine, name, key)
        if being_prepared(engine, name, key):
            raise Park(f"{key} is already being prepared.")
        if reason := source.guard(prep):
            raise Park(f"{key} can't be prepared: {reason}")
        return stages, new

    stages, new = checked()  # before the read and any label, so a refusal costs and writes nothing
    found = rate(engine, cfg, name, key, {kind: value for kind, value in (("size", size), ("risk", risk)) if value})
    if found.read:  # the lock was let go, so the ticket can have closed, queued or started
        stages, new = checked()
    chosen, rated = found.size, found.risk
    by, rated_by = ("you" if one == "prepare" else one for one in (found.sized_by, found.rated_by))
    if new:
        talks = preparing(repo, chosen, rated)
    pipeline = None if talks == "none" else load(talks, path, name)  # before the label, as a broken file stops here
    if new:
        if size:
            source.set_size(prep, size)
        if risk:
            source.set_risk(prep, risk)
        if by != "ai":  # a read is logged as it's made
            engine.store.note(name, prep, "sized", size=chosen, by=by, suggested=suggested)
        if rated_by != "ai":
            engine.store.note(name, prep, "rated", risk=rated, by=rated_by, suggested=suggested_risk)
    if pipeline is None:
        try:
            if chosen == "S":
                source.fill_small_estimate(prep)  # a move can need it
            source.move(prep, "designed")
            try:
                source.enqueue(prep)
            except Exception:
                source.dequeue(prep)  # it labels before it moves, and a queued ticket isn't asked its size
                raise
        except ToolError as refused:
            if not re.search(r"\(400\):.* is required", str(refused)):  # how jira_open words a refusal over a required field
                raise
            raise ToolError(f"{refused} Fill the field it names on {key}, then `workshop prepare {name}/{key}` moves it again.") from refused
        source.sign(prep, "designed")  # last, so a move that fails leaves a ticket you can size again
        print(f"{name}/{key} needs no talk, so it's queued. Delivery's tasks step plans it.")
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
    """The run a blocked ticket can start on top of: its one blocker's, with a PR open, in a repo that stacks."""
    blocker = re.fullmatch(r"blocked by #?([\w.-]+)\.", reason)
    if not repo.get("stack") or not blocker:
        return None
    # A source names a blocker by its own key, and in a repo with several the run's key has the blocked ticket's prefix.
    found = f"{key.partition(':')[0]}:{blocker[1]}" if "sources" in repo else blocker[1]
    if not engine.store.exists(name, found):
        return None
    below = engine.store.load(name, found)
    if not below.pr or below.landed or below.merged_by or below.on_a_pr:
        return None
    depth = 1 + sum(1 for _ in engine.store.stacked_on(below))
    return below if depth < STACK_DEPTH else None

def running(engine: Engine) -> list[Run]:
    return [r for r in engine.store.all() if r.status == "running" and not r.preparing and not r.wake_at and not r.queued_at]  # a talk waits on you, so it takes no slot

def work_of(cfg: dict[str, Any]) -> Work:
    """Your hours, which any wait on you is counted in."""
    return hours_of(cfg.get("throttle", {}))

def read_limits(engine: Engine) -> None:
    engine.throttle.update(engine.tools.claude_usage())

def your_pile(engine: Engine, cfg: dict[str, Any]) -> str:
    limit = cfg.get("max_waiting", 0)
    return full_pile(engine.store.all(), engine.store.read(SNAPSHOT).get("prs", {}).get("items", []), limit, Standing.settled_in(engine.store, time.time(), cfg.get("done_hours", DONE_HOURS))) if limit else ""

def set_room(engine: Engine, cfg: dict[str, Any]) -> None:
    engine.full = lambda: len(running(engine)) >= cfg.get("max_active", 2)

def no_room(engine: Engine, cfg: dict[str, Any]) -> bool:
    active = running(engine)
    return len(active) >= cfg.get("max_active", 2) or bool(engine.throttle.hold_new(len(active)) or your_pile(engine, cfg))

def open_prs_held(engine: Engine, cfg: dict[str, Any], name: str) -> str:
    """Why the repo starts no new ticket, if its open PRs are at max_open_prs. From the run files, so it costs no calls."""
    if not (limit := cfg["repos"][name].get("max_open_prs", 0)):
        return ""
    count = sum(bool(r.repo == name and r.pr and not r.on_a_pr and not r.landed and not r.merged_by) for r in engine.store.all())
    return f"{count} open PRs, at max_open_prs" if count >= limit else ""

def overlap_held(engine: Engine, cfg: dict[str, Any], name: str, key: str, below: Run | None) -> str:
    """Why a ticket waits, if a started delivery in its repo plans to change one of its files. The runs below it in its stack hold nothing, as it builds on them."""
    until = cfg["repos"][name].get("overlap_waits_for", "merge")
    if not (runs := holding(engine.store, name, until)) or not (ours := workstreams.talked(engine.store, name, key)):
        return ""
    under = {below.key, *(layer.key for layer in engine.store.stacked_on(below))} if below else set()
    return waits_for(engine.store, runs, ours, until, under)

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

    def take(self, patience: float = 0, say: Callable[[str], None] | None = None, saving: bool = False) -> bool:
        """Without patience it never goes ahead of one waiting. With it, it waits its turn, and says who holds the lock once. Where the code on disk changed since this started, it lets go and says no: a tick or an update ran meanwhile, and the next run picks the work up with the new code. A save of an act already done (`saving`) runs whatever the code."""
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

class LockLost(ToolError):
    """The lock couldn't be taken back after a wait, so nothing more may be done."""


@contextmanager
def unlocked(lost: str = "") -> Iterator[None]:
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
            raise LockLost(f"{lost or done()} {busy(turn.root)}")

def waited(root: Path, work: Callable[[], None], what: str = "", saving: bool = False) -> None:
    """For what a person asks for, which no later tick would pick up, so it waits its turn rather than give up. `saving` is for the record of an act already done, which must run whatever the code."""
    if not locked(root, work, PATIENCE, what, lambda said: print(f"{said} This runs in its turn.", file=sys.stderr, flush=True), saving=saving):
        if saving:
            raise ToolError(f"{done()} {busy(root)}")
        if code_commit() != STARTED:
            raise ToolError(MOVED)
        raise ToolError(f"Workshop stayed busy for {PATIENCE // 60} minutes, so nothing happened. {busy(root)}")
