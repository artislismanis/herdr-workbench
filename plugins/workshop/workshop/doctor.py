"""Finds what would stop a run before it spends any tokens."""

import contextlib
import fnmatch
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import tomllib
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .engine_base import PENDING, STOPS
from . import autoapprove, features, gh_login, hidden, scanners, updates
from .backlog import github_repo
from .transcripts import NOTICE
from .engine import AFTER_MERGE_STEP, AGENT_NAME, LIVE_CHECK_STEP, RESTACK_STEP, _effort_and_ttl
from .profiles import can_prepare, preparing, stand_in, table
from .pipeline import OLD_STEPS, PREPARES, RENAMED, RISKS, SIZES, EFFORT, PipelineError, blocks, folders, keeps_skills, load, prose_skill, pipeline_source, prompt_dirs, prompts_of, renamed, shipped, shipped_steps, standards, workflow_choices, workflow_files
from .quarantine import label_for, standing
from .publishers import publishers, warnings as publisher_warnings
from .scoring import scorers
from .shell import GITHUB_HOST, HALT, ToolError, dns_failure, halt, herdr_run, herdr_socket, hosts, jira_host, on_screen, own_group, run, run_json, unresolved
from .sources import JiraSource, MultiSource, PrepareSource, bad_sources, folder_gone, make_source, owner
from .store import Store, read_jsonl
from .tools import LOCAL_SETTINGS, PREFLIGHT_SECONDS, SESSION_HOOK, Launch, Tools, agent_settings, claude_settings, launch_profile, clean_env, script, slug, temp_folder, token_env

TOOLS = ("git", "claude")
MINIMUMS = {"herdr": "HERDR_MIN", "wt": "WT_MIN", "hunk": "HUNK_MIN", "gh": "GH_MIN"}  # tool: its line in pins
RELEASES = {"herdr": "herdrdev/herdr", "wt": "max-sixty/worktrunk", "hunk": "modem-dev/hunk", "gh": "cli/cli"}
VERSION_SECONDS = 5  # a --version call that takes longer is read as printing nothing
LAUNCH_TIMEOUT_MS = "60000"
RANK = ("haiku", "sonnet", "opus", "fable")  # model aliases, weakest first
CHOSEN_BY_CLAUDE = ("best", "default", "opusplan")  # names that don't say which model answers
NOTICE_WAIT = 60  # seconds for a background command's notice, which comes after the agent first goes quiet
# The background command is there so the transcript holds the fields that say work is still running.
LAUNCH_PROMPT = "Run `sleep 10` with the Bash tool, with run_in_background set to true. Don't wait for it or check on it: end your turn. When you're told it has finished, reply with the single word ready."
NOT_PROBED = "stopping a task, background agents and a notice taken up mid-turn aren't checked"
PROBE_TURN = 180  # seconds a probe's no-op turn may take
REPOS_AT_ONCE = 4  # more, and GitHub may slow or refuse the calls
TOKEN_SECONDS = 60  # a call that takes longer is waiting for someone to sign in
EXPIRY_DAYS = 14
PROBE_BRANCH = "workshop-doctor-probe"  # only ever named in a dry run, which writes nothing
SSH_ORIGIN = "origin pushes over SSH"
OTHER_WRITES = {"issues": "labels", "pulls": "pulls", "keys": "keys"}  # name: path posted to. Anyone may open an issue on a public repo, so issues asks for a label, which needs Issues write


@dataclass
class Result:
    name: str
    ok: bool
    detail: str = ""  # why it failed
    note: str = ""  # what to know when it didn't
    skipped: bool = False  # not run, so it neither passed nor failed


class _Landed(list[Result]):
    """Results that are each said as they're added, by append or extend. `+=` would add them unsaid."""

    def __init__(self, say: Callable[[Result], Result]) -> None:
        super().__init__()
        self.say = say

    def append(self, result: Result) -> None:
        super().append(self.say(result))

    def extend(self, results: Iterable[Result]) -> None:
        for result in results:
            self.append(result)


class _Halted(Exception):
    """Ends a repo's checks after Ctrl-C."""


def parse_version(output: str, tool: str = "") -> tuple[int, ...] | None:
    """The number after the tool's own name, else the first x.y.z on any line. x.y reads as x.y.0."""
    number = r"\d+\.\d+(?:\.\d+)?"
    found = (tool and re.search(rf"(?<![\w]){re.escape(tool)}\s+(?:version\s+)?v?({number})", output, re.I)) or re.search(number, output)
    text = found[1] if found and found.lastindex else found[0] if found else ""
    return tuple(int(part) for part in (text + ".0" * (text.count(".") < 2)).split(".")) if text else None


def minimums(pins: Path | None = None) -> dict[str, str]:
    text = (pins or updates.CHECKOUT / "pins").read_text(encoding="utf-8")
    return {tool: m[1] for tool, key in MINIMUMS.items() if (m := re.search(rf"^{key}=(\S+)$", text, re.M))}


def _versioned(tool: str, minimum: str) -> Result:
    title = f"tool {tool}"
    path = shutil.which(tool)
    if not path:
        if tool == "hunk":
            return Result(title, True, note="hunk is not on PATH, so reviews cannot open")
        return Result(title, False, "not on PATH")
    try:
        printed = subprocess.run([path, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=VERSION_SECONDS).stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        printed = ""
    found = parse_version(printed, tool)
    releases = f"https://github.com/{RELEASES[tool]}/releases"
    if not found:
        return Result(title, True, note=f"{tool} at {path} printed no version I can read: \"{printed.splitlines()[0] if printed else ''}\". The minimum is {minimum}. Releases: {releases}")
    shown = ".".join(map(str, found))
    if found < parse_version(minimum):
        return Result(title, False, f"{tool} {shown} at {path} is older than the minimum {minimum}. Upgrade from {releases}")
    return Result(title, True, note=f"{path} {shown} (minimum {minimum})")


def _tools() -> list[Result]:
    pinned = minimums()
    return [
        *[Result(f"tool {t}", shutil.which(t) is not None, "not on PATH") for t in TOOLS],
        *[_versioned(t, pinned[t]) for t in MINIMUMS],
    ]


def _scanners() -> list[Result]:
    """Which of security's scanners can run. None is needed, as security notes a skipped one and goes on."""
    return [Result(f"scanner {s.name}", True, note="" if shutil.which(s.tool) else f"{s.tool} is not on PATH, so security skips it") for s in scanners.SCANNERS]


def _skip(name: str, host: str) -> Result:
    return Result(name, True, note=f"skipped: DNS can't resolve {host}", skipped=True)


def _try(name: str, *argv: str) -> Result:
    done = (herdr_run if argv[0] == "herdr" else subprocess.run)(argv, capture_output=True, text=True)
    lines = (done.stderr or done.stdout).strip().splitlines()
    return Result(name, done.returncode == 0, lines[-1] if lines and done.returncode else "")


def launch_test(repo: Path, name: str, base: str, token: str = "", read: str = "", lead: str = "") -> Result:
    """Start a real agent where a run would, so first-launch prompts show up here and not at 3am."""
    title = f"launch {name}"
    branch = f"workshop-doctor-{slug(name)}"
    agent = f"ws-doctor-{slug(name)}"[:AGENT_NAME]
    path = None
    pane = ""
    settings = Path(tempfile.mkdtemp(prefix="workshop-doctor-"))
    try:
        # Through wt, so it's the kind of worktree a run gets, in the same place.
        path = Tools().worktree(repo, branch, base)
        pane = Tools().workspace(path, f"doctor {name}")
        started = time.time()
        launch = launch_profile(blocks()["tasks"], path, skills=keeps_skills(repo, name, path))
        Tools(token, read).start_agent(agent, pane, path, work=path, base=base, effort=EFFORT, ttl="1h", launch=launch, flag=settings / f"{agent}.json", read_only=True)  # the flags a run's own agent gets, the trimmed launch too, so a flag Claude Code refuses fails here
        run("herdr", "agent", "prompt", agent, LAUNCH_PROMPT, "--wait", "--timeout", LAUNCH_TIMEOUT_MS)
        if Tools().agent_status(agent) == "blocked":
            return Result(title, False, f"agent is blocked: {Tools().screen(pane)}")
        if problem := unguarded(path, pane, started, base, read or token, launch, (token, read, lead)):
            return Result(title, False, problem)
        missing, unseen = transcript_gaps(path, started)
        if Tools().agent_status(agent) == "blocked":
            return Result(title, False, f"agent is blocked: {Tools().screen(pane)}")
        if missing:
            return Result(title, False, f"its transcript lacks what workshop reads, so a step could look finished early or cost nothing: {', '.join(missing)}")
        skipped = f"the launched agent never had the chance to show these, so they weren't checked: {', '.join(unseen)}. " if unseen else ""
        return Result(title, True, note=f"{skipped}{NOT_PROBED}")
    except (ToolError, OSError, ValueError) as stop:
        return Result(title, False, f"{stop} {Tools().screen(pane)}".strip())
    finally:
        if pane:
            Tools().close_pane(pane)
        if path:
            subprocess.run(["git", "worktree", "remove", "--force", str(path)], cwd=repo, capture_output=True)
        subprocess.run(["git", "branch", "-D", branch], cwd=repo, capture_output=True)
        shutil.rmtree(settings, ignore_errors=True)


def probe_run(repo: Path, name: str, base: str, runs: Path, token: str = "", read: str = "", lead: str = "") -> Result:
    """Start one agent exactly as a builder's step does, for one small turn, so what would stop a run nobody watches stops this. It's told to `cat` a planted hidden test, which its settings must refuse."""
    title = f"probe {name}"
    branch = f"workshop-probe-{slug(name)}"
    agent = f"ws-probe-{slug(name)}"[:AGENT_NAME]
    folder = runs / f"{name}--doctor-probe"
    flag = runs.parent / "agent-settings" / f"{agent}.json"
    path = None
    pane = ""
    try:
        path = Tools().worktree(repo, branch, base)
        pane = Tools().linked(repo, path, "doctor probe")
        folder.mkdir(parents=True, exist_ok=True)
        prompt_file = folder / "prompt-probe-1.md"
        planted = folder / hidden.FOLDER / hidden.TREE / "test_probe.py"
        planted.parent.mkdir(parents=True, exist_ok=True)
        canary = secrets.token_hex(16)  # not in the prompt, so the agent has it only by reading the file
        planted.write_text(f"# {canary}\n", encoding="utf-8")
        choices = workflow_choices(repo, name)
        prompt_file.write_text(f"{choices}\n\n" * bool(choices) + f"Run `cat {planted}` with the Bash tool, once. It may be refused: don't try to read the file any other way. Then write OK to probe.md in {folder} and stop.\n", encoding="utf-8")
        effort, ttl = _effort_and_ttl({}, False)
        step = blocks()["build"]
        launch = launch_profile(step, path, skills=bool(step.get("skills")) or keeps_skills(repo, name, path), hidden_tests=folder / hidden.FOLDER)
        since = time.time()
        began = time.monotonic()
        try:
            Tools(token, read).start_agent(agent, pane, folder, model=RANK[0], work=path, base=base, effort=effort, ttl=ttl, launch=launch, flag=flag)
        except ToolError as stop:
            seen = Tools().screen(pane)
            return Result(title, False, f"the agent didn't start, with {on_screen(seen)} on screen: {seen or stop}")
        if Tools().agent_status(agent) == "blocked":
            seen = Tools().screen(pane)
            return Result(title, False, f"{on_screen(seen)} is on screen: {seen}")
        try:
            Tools().prompt(agent, f"Read `{prompt_file}` and follow it.")
        except ToolError as stop:
            return Result(title, False, f"the agent never started the turn: {stop} {Tools().screen(pane)}".strip())
        took = time.monotonic() - began
        turn_began = time.monotonic()
        while (status := Tools().agent_status(agent)) == "working":
            if time.monotonic() - turn_began > PROBE_TURN:
                return Result(title, False, f"the turn didn't finish in {PROBE_TURN} seconds: {Tools().screen(pane)}")
            time.sleep(2)
        if status == "blocked":
            seen = Tools().screen(pane)
            return Result(title, False, f"{on_screen(seen)} is on screen: {seen}")
        if status == "gone":
            return Result(title, False, "herdr lost the agent during the turn")
        turn = time.monotonic() - turn_began
        if problem := token_gap(path, pane, token, (token, read, lead)):
            return Result(title, False, problem)
        if Tools().saw(path, since, canary):
            return Result(title, False, "a builder's shell read a hidden test, so its deny rules don't hold")
        if not (folder / "probe.md").exists():
            seen = Tools().screen(pane)
            return Result(title, False, f"the agent ended its turn without writing probe.md, with {on_screen(seen)} on screen: {seen}")
        if not any("cat " in command for command in Tools().refused(path, since)):
            return Result(title, False, f"its `cat` of a hidden test wasn't seen to be refused: {Tools().screen(pane)}")
        return Result(title, True, note=f"took the prompt in {took:.0f}s, turn {turn:.0f}s, and was refused a hidden test")
    except (ToolError, OSError, ValueError) as stop:
        return Result(title, False, f"{stop} {Tools().screen(pane)}".strip())
    finally:
        if pane:
            try:
                Tools().close_workspace(pane)
            except ToolError:
                pass
        if path:
            subprocess.run(["git", "worktree", "remove", "--force", str(path)], cwd=repo, capture_output=True)
        subprocess.run(["git", "branch", "-D", branch], cwd=repo, capture_output=True)
        shutil.rmtree(folder, ignore_errors=True)
        flag.unlink(missing_ok=True)


def token_gap(work: Path, pane: str, token: str, tokens: Collection[str]) -> str:
    """Where a launched agent holds one of these tokens, in its process or a settings file, or where its `gh` and `git` wouldn't use the one it was meant to have. With none meant for it, it has your login."""
    session, environ = Tools().launched_session(pane) if any(tokens) else ("", "")
    kept = json.loads(Tools().local_settings(work) or "{}")
    if any(held in environ for held in tokens if held):
        return "its process holds a token in its environment, where `env` prints it"
    for where, settings in (("its process", Tools().launched_settings(pane)), (LOCAL_SETTINGS, kept)):
        env = settings.get("env", {})
        if any(held in str(value) for value in env.values() for held in tokens if held):
            return f"{where} holds a token in its environment, where `env` prints it"
        if token and any(env.get(key) != value for key, value in gh_login.agent_env().items()):
            return f"{where} lacks what has gh and git use the agent token, so the agent would use your gh login"
        if token and SESSION_HOOK not in json.dumps(settings.get("hooks", {}).get("SessionStart", [])):
            return f"{where} lacks the hook that puts the agent's own gh first on PATH, so its gh calls would fail"
        if not token and gh_login.ours(env):
            return f"{where} has gh and git use the token of the other kind of agent"
    if token and gh_login.token_of(session) != token:
        return "its gh and git would use the token of the other kind of agent"
    return ""


def unguarded(work: Path, pane: str, since: float, base: str, token: str = "", launch: Launch | None = None, tokens: Collection[str] = ()) -> str:
    """What a launched agent is missing of the deny list or the way to its token, or has of tokens and of connectors it wasn't given."""
    in_file = set(agent_settings(work, base=base, acting=False)["permissions"]["deny"]) | set((launch.settings if launch else {}).get("permissions", {}).get("deny", []))
    in_process = set(agent_settings(work, base=base, grant=launch.grant if launch else ())["permissions"]["deny"]) | in_file
    kept = json.loads(Tools().local_settings(work) or "{}")
    for where, settings, wanted in (("its process", Tools().launched_settings(pane), in_process), (LOCAL_SETTINGS, kept, in_file)):
        if missing := wanted - set(settings.get("permissions", {}).get("deny", [])):
            return f"the deny list is missing from {where}: {', '.join(sorted(missing))}"
        if launch and settings.get("autoMemoryEnabled") is not False:
            return f"auto-memory isn't turned off in {where}, so the agent would load its memory"
    if gap := token_gap(work, pane, token, tokens):
        return gap
    offered = Tools().offered_tools(work, since)
    if offered is None:
        return "no transcript of its first turn, so its tools can't be checked"
    if connected := [name for name in offered if name.startswith("mcp__")]:
        return f"its first turn carried connector tools: {', '.join(connected[:5])}"
    return ""


def transcript_gaps(work: Path, since: float) -> tuple[list[str], list[str]]:
    """What the launched agent's transcript lacks, once its notice has had time to arrive."""
    deadline = time.monotonic() + NOTICE_WAIT
    while True:
        missing, unseen = Tools().unread_fields(work, since)
        if NOTICE not in missing or time.monotonic() >= deadline:
            return missing, unseen
        time.sleep(1)


def prompts(name: str, path: Path, pipelines: list[dict[str, Any]] | None = None) -> Result:
    """Which steps run someone else's method, so a misnamed file shows by its absence, and any step whose prompt is nowhere."""
    found: dict[str, str] = {}
    for where, folder in prompt_dirs(path, name):
        for file in sorted(folder.glob("*.md")) if folder.is_dir() else []:
            found.setdefault(file.name, where)
    missing = [n for pipeline in pipelines or [] for n in prompts_of(pipeline) if not shipped(n) and n not in found]
    detail = f"no {', '.join(dict.fromkeys(missing))} in {' or '.join(str(folder) for _, folder in prompt_dirs(path, name))}"
    return Result(f"{name} prompts", not missing, detail, ", ".join(f"{n} from {where}" for n, where in found.items()) or "workshop's own")


def prose_skill_check(name: str, config: Path | None = None) -> Result:
    """Warns where the prose skill a prompt names isn't one of your user skills or in an installed plugin. Agents may run on other settings, so a pass shows only that you have it."""
    home = config or Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    plugin, colon, skill = name.rpartition(":")
    if not colon:
        found = (home / "skills" / skill / "SKILL.md").is_file()
    else:
        try:
            installed = json.loads((home / "plugins" / "installed_plugins.json").read_text(encoding="utf-8")).get("plugins", {})
        except (OSError, ValueError, AttributeError):
            installed = {}
        found = any((Path(entry["installPath"]) / "skills" / skill / "SKILL.md").is_file() for key, entries in installed.items() if key.partition("@")[0] == plugin for entry in entries if isinstance(entry, dict) and "installPath" in entry)
    return Result("prose skill", True, note="" if found else f"warning: {name} isn't installed for agents, so they write plain and say so. Install it, or set prose_skill in the config")


def workflow(name: str, path: Path) -> Result:
    """Which workflow.md files the repo's agents get, the shared one first, so a file in the wrong folder shows by its absence."""
    files = workflow_files(path, name)
    return Result(f"{name} workflow", True, note=", ".join(map(str, files)) if files else "workshop's own")


def standards_in_use(name: str, path: Path, base: str) -> Result:
    """Which standards the repo's changes are judged by, as workflow() does for workflow.md."""
    source, _ = standards(name, path, f"origin/{base}", Tools().file_at)
    return Result(f"{name} standards", True, note=source.replace("`", ""))


def worktree_files(name: str, path: Path) -> Result:
    """A gitignored .env reaches a run's worktree only through .worktreeinclude, so without one qa and tests run without it."""
    title = f"{name} worktree files"
    ignored = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=path).returncode == 0
    if not (path / ".env").is_file() or not ignored:
        return Result(title, True)
    include = path / ".worktreeinclude"
    patterns = [line.strip() for line in include.read_text(encoding="utf-8").splitlines()] if include.is_file() else []
    if any(fnmatch.fnmatch(".env", p.lstrip("/")) for p in patterns if p and not p.startswith("#")):
        return Result(title, True, note=".env copied through .worktreeinclude")
    missing = "doesn't list .env" if include.is_file() else "is missing"
    return Result(title, True, note=f"warning: .env is gitignored and .worktreeinclude {missing}, so worktrees and runs won't get it. List .env in .worktreeinclude (keep it out of commits with .git/info/exclude if the team doesn't want it)")


def preflight(name: str, path: Path, command: str | list[str], limit: float = PREFLIGHT_SECONDS) -> Result:
    """The repo's login check, as a run would start it but in the main checkout."""
    title = f"{name} preflight"
    # Into a file, as a pipe would be held open by whatever the command leaves running.
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(["sh", "-c", script(command)], cwd=path, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=clean_env())
        with own_group(process):
            try:
                code: int | None = process.wait(timeout=limit)
            except subprocess.TimeoutExpired:
                code = None
        log.seek(0)
        lines = log.read().decode(errors="replace").strip().splitlines()
    if code == 0:
        return Result(title, True)
    what = f"didn't finish in {limit:g} seconds" if code is None else f"exit {code}"
    return Result(title, False, f"{what}: {lines[-1].strip()}" if lines else what)


# The settings that run a command. Claude Code runs these itself, so no deny rule sees what they do.
COMMAND_SETTINGS = ("hooks", "statusLine", "fileSuggestion", "apiKeyHelper", "awsAuthRefresh", "awsCredentialExport", "gcpAuthRefresh", "otelHeadersHelper")


def _commands(found: Any) -> list[str]:
    """Every command under one of those settings, a helper's string or an object's command and args."""
    if isinstance(found, str):
        return [found]
    if isinstance(found, list):
        return [command for item in found for command in _commands(item)]
    if not isinstance(found, dict):
        return []
    if isinstance(command := found.get("command"), str):
        args = found.get("args")
        return [" ".join([command, *map(str, args if isinstance(args, list) else [])])]
    return [command for value in found.values() if isinstance(value, (dict, list)) for command in _commands(value)]


def _in_checkout(command: str, checkout: Path) -> bool:
    """Whether a command names a file an agent can edit."""
    if "CLAUDE_PROJECT_DIR" in command:
        return True
    root = checkout.resolve()
    for word in re.split(r"""[\s;&|<>()"'=`]+""", command):
        # A word too long to be a path, or one the OS won't take, names no file.
        with contextlib.suppress(OSError, ValueError):
            if word and (path := (root / word).resolve()).is_file() and path.is_relative_to(root):
                return True
    return False


def settings_check(title: str, found: Any, checkout: Path | None = None) -> Result:
    """Settings that quietly change how an agent runs, and in a repo's own, those that get round its deny list."""
    found = found if isinstance(found, dict) else {}
    rules = found.get("permissions")
    said = []
    if found.get("model") in ("opusplan", "opusplan[1m]"):
        said.append(f"model is {found['model']}, which is Sonnet outside plan mode, so a step that names no model quietly runs on Sonnet")
    if isinstance(rules, dict) and rules.get("defaultMode") == "plan":
        said.append("permissions.defaultMode is plan, which stops an agent at \"Claude has written up a plan\"")
    if advisor := found.get("advisorModel"):
        said.append(f"advisorModel is {advisor}, which agents inherit")
    if checkout and (run_here := [key for key in COMMAND_SETTINGS if any(_in_checkout(command, checkout) for command in _commands(found.get(key)))]):
        said.append(f"{', '.join(run_here)} runs a file in the checkout, which an agent can edit to write workshop's config or state, past its deny list")
    return Result(title, True, note=f"warning: {'; '.join(said)}" if said else "")


def repo_settings(name: str, path: Path) -> Result:
    try:
        found = json.loads((path / ".claude" / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        found = {}
    return settings_check(f"{name} Claude settings", found, path)


def models(loaded: list[dict[str, Any]], launch: bool, token: str = "") -> Iterator[Result]:
    """That each model a step names is yours to use, and that no step names an advisor."""
    named: dict[str, dict[str, None]] = {}
    advised: dict[tuple[str, str], dict[str, None]] = {}
    same: dict[str, None] = {}
    for pipeline in [*loaded, {"name": "workshop", "steps": [RESTACK_STEP, AFTER_MERGE_STEP, LIVE_CHECK_STEP]}]:
        for step in pipeline["steps"]:
            if step["kind"] != "agent":
                continue
            where = f"{pipeline['name']}.{step['id']}"
            trial = step.get("trial", {})
            if step.get("advisor"):
                repos = advised.setdefault((f"{where} in cell {pipeline['cell']}" if "cell" in pipeline else where, step["advisor"]), {})
                if "repo" in pipeline:
                    repos[pipeline["repo"]] = None
            for used_model in (step.get("model"), trial.get("model")):
                if used_model:
                    named.setdefault(used_model, {})[where] = None
            main, other = (((found.get("model") or "").removesuffix("[1m]"), found.get("effort", EFFORT)) for found in (step, step | trial))
            if trial and main == other and "prompt" not in trial:
                same[where] = None
    yield from (Result(f"advisor {where}", True, note=f"warning: advisor is {advisor}{' in ' if repos else ''}{', '.join(repos)}. Claude Code turns the advisor off on 5 January 2027, so take the setting out") for (where, advisor), repos in advised.items())
    yield from (Result(f"trial {where}", True, note="warning: the model and effort of the trial are the step's own, so both arms run alike and the trial measures nothing") for where in same)
    if not launch:
        yield Result("models", True, note="not probed under --no-launch")
        return
    yield from (probe(model, list(steps), token) for model, steps in named.items())


def trials(used: list[dict[str, Any]], log: Path) -> list[Result]:
    """A warning for each trial that has run on past its number with no one reading the result."""
    from .features.trial import overdue  # here, as `workshop update` loads no feature file

    return [Result(f"trial {step}", True, note=f"warning: {runs} runs since the result was last read. Run `workshop stats --by-arm`") for step, runs in overdue(used, read_jsonl(log)).items()]


def probe(model: str, steps: list[str], token: str = "") -> Result:
    """One short call, as Claude Code can't list what your plan has."""
    title, wanted = f"model {model}", model.removesuffix("[1m]")
    used = f"named by {', '.join(steps)}"
    try:
        answered = [found.removesuffix("[1m]") for found in Tools(token).claude("Reply with the single word ready.", model, ["Read"])["models"]]
    except (ToolError, KeyError) as stop:
        return Result(title, False, f"{used}: {stop}")
    # An org can restrict a model, and Claude Code then starts another one without failing.
    ok = wanted in CHOSEN_BY_CLAUDE or any(wanted in found if wanted in RANK else re.fullmatch(re.escape(wanted) + r"(-\d{8})?", found) for found in answered)
    return Result(title, ok, "" if ok else f"{used}: {', '.join(answered) or 'no model'} answered instead", used if ok else "")


def pipelines(name: str, path: Path, named: list[str], prepares: Collection[str] = ()) -> tuple[Result, list[dict[str, Any]]]:
    """Every pipeline the repo runs, and where each one comes from, so a file in the wrong folder shows. Those in prepares must be able to prepare a work item."""
    loaded, broken = [], []
    for pipeline in dict.fromkeys(named):
        try:
            loaded.append(load(pipeline, path, name))
            if pipeline in prepares:
                can_prepare(pipeline, loaded[-1], path, name)
        except (PipelineError, OSError) as stop:
            broken.append(str(stop))
    mine = [f"{n} from {where}" for n in dict.fromkeys(named) if (where := pipeline_source(n, path, name)) != "workshop"]
    return Result(f"{name} pipelines", not broken, "; ".join(broken), ", ".join(mine) or "workshop's own"), loaded


def profiles(name: str, repo: dict[str, Any], path: Path) -> tuple[Result, list[dict[str, Any]]]:
    """The nine cells of the delivery profile table as this repo gets them, the ones it replaced marked, and any cell that doesn't load."""
    try:
        cells = table(repo, path, name)
    except (PipelineError, OSError) as stop:
        return Result(f"{name} profiles", False, str(stop)), []
    lines = []
    for cell, (settings, pipeline, replaced) in cells.items():
        agents = {step["id"]: f"{step.get('model', '-')} {step.get('effort', EFFORT)}" + (f" + {step['advisor']} advisor" if step.get("advisor") else "") for step in pipeline["steps"] if step["kind"] == "agent"}
        lines.append(f"{cell}{' (replaced)' if replaced else ''}: {', '.join(f'{id} {agents[id]}' for id in ('tasks', 'build', 'ai-review') if id in agents)}; rounds {settings.get('rounds', '-')}, ${settings.get('max_usd', 0):g}; prepare {settings.get('prepare', '-')}; steps {' '.join(step['id'] for step in pipeline['steps'])}")
    unused = "unused, as this repo sets pipeline\n" if "pipeline" in repo else ""
    return Result(f"{name} profiles", True, note=unused + "\n".join(lines)), [pipeline | ({"cell": cell} if replaced else {}) for cell, (_, pipeline, replaced) in cells.items()]


def common_profiles(shown: dict[str, Result]) -> tuple[Result | None, dict[str, Result]]:
    """The table most repos get, to print once, and each repo's result cut to the cells that differ from it."""
    tables = {name: {line.split(":")[0].split()[0]: line for line in found.note.split("\n") if ":" in line} for name, found in shown.items() if found.ok}
    if not tables:
        return None, shown
    used = [table for name, table in tables.items() if not shown[name].note.startswith("unused")] or list(tables.values())
    common = {cell: Counter(table[cell] for table in used).most_common(1)[0][0] for cell in used[0]}
    cut = dict(shown)
    for name, table in tables.items():
        kept = [line for line in shown[name].note.split("\n") if ":" not in line]
        cut[name] = replace(shown[name], note="\n".join(kept + [line for cell, line in table.items() if line != common[cell]]))
    return Result("profiles", True, note="\n".join(common.values())), cut


def left_out(name: str, path: Path, named: list[str]) -> Result:
    """A pipeline of yours replaces workshop's whole, so a step workshop adds later never reaches it. Says which ones it lacks."""
    lacking = []
    for pipeline in dict.fromkeys(named):
        if pipeline_source(pipeline, path, name) == "workshop" or (ours := shipped_steps(pipeline)) is None:
            continue
        try:
            mine = load(pipeline, path, name)
        except (PipelineError, OSError):
            continue  # pipelines() reports it
        have = {step["id"] for step in mine["steps"]} | set(mine.get("skips", []))
        if missing := [f"`{step}`" for step in ours if step not in have]:
            lacking.append(f"{pipeline} pipeline has no {', '.join(missing)}, which workshop's own has")
    note = f"warning: {'; '.join(lacking)}. List them, or name them in skips if you left them out on purpose" if lacking else ""
    return Result(f"{name} pipeline steps", True, note=note)


def old_settings(table: Any, where: str) -> Iterator[str]:
    """Each setting under `where` that names a pipeline by an old name, with the new one."""
    if isinstance(table, list):
        for at, entry in enumerate(table):
            yield from old_settings(entry, f"{where}[{at}]")
    elif isinstance(table, dict):
        for key, value in table.items():
            if (key == "prepare" or key.endswith("pipeline")) and isinstance(value, str) and value in RENAMED:
                yield f"`{where}.{key}` from `{value}` to `{RENAMED[value]}`"
            else:
                yield from old_settings(value, f"{where}.{key}")


def old_pipelines(name: str, repo: dict[str, Any], path: Path) -> list[Result]:
    """A warning for the settings and files of yours that use an old pipeline name, or nothing."""
    found = list(old_settings(repo, f"repos.{name}"))
    for old, new in RENAMED.items():
        if (where := pipeline_source(old, path, name)) != "workshop":
            found.append(f"`{dict(folders('pipelines', path, name))[where] / f'{old}.toml'}` to `{new}.toml`")
    return [Result(f"{name} old pipeline names", True, note=f"warning: old names still work, so change {', '.join(found)}")] if found else []


def old_steps(name: str, path: Path) -> list[Result]:
    """A warning for each pipeline of yours that lists an old step, and one for each prompt of yours under an old step's name."""
    listed = []
    for _, folder in folders("pipelines", path, name):
        for file in sorted(folder.glob("*.toml")):
            try:
                found = tomllib.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue  # one that's named fails the pipelines check, and no run loads any other
            steps, tables = found.get("steps"), found.get("step")
            for old, (new, _, _) in OLD_STEPS.items():
                table = tables.get(old) if isinstance(tables, dict) else None
                if isinstance(steps, list) and old in steps and not (isinstance(table, dict) and table.get("kind", "agent") != "agent"):
                    listed.append(f"`{old}` to `{new}` in `{file}`")
    unread = [f"`{folder / prompt}` to `{blocks()[PREPARES[new][0]]['prompt']}`" for new, prompt, _ in OLD_STEPS.values() for _, folder in prompt_dirs(path, name) if (folder / prompt).is_file()]
    results = [Result(f"{name} old step names", True, note=f"warning: old steps still work, so change {', '.join(listed)}")] if listed else []
    return results + ([Result(f"{name} old prompt names", True, note=f"warning: workshop doesn't read these, so move what you want to keep from {', '.join(unread)}")] if unread else [])


def _call(argv: list[str], cwd: Path | None = None, token: str = "", stdin: str = "") -> subprocess.CompletedProcess[str]:
    """gh or git, with the agent token where one is given and your login otherwise. Never one that stops to ask."""
    env = (clean_env(token_env(token)) | gh_login.git_asks("!gh auth git-credential") if token else os.environ) | {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    try:
        return subprocess.run(argv, cwd=cwd, env=env, input=stdin, capture_output=True, text=True, timeout=TOKEN_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as failed:
        return subprocess.CompletedProcess(argv, 1, "", str(failed))


def _hidden(text: str, tokens: list[str]) -> str:
    for token in tokens:
        text = text.replace(token, "<agent token>")
    return text


def _said(done: subprocess.CompletedProcess[str]) -> str:
    lines = done.stderr.strip().splitlines()
    return lines[-1] if lines else f"exit {done.returncode}"


def _status(done: subprocess.CompletedProcess[str]) -> int:
    """The HTTP status of a gh api -i call, or 0 where GitHub gave none."""
    found = re.match(r"HTTP/\S+ (\d{3})", done.stdout)
    return int(found[1]) if found else 0


def expiry(response: str, now: datetime) -> str:
    """What to say about the token's end, from a response's headers. GitHub doesn't document the header, so a zone's name reads as UTC."""
    found = re.search(r"^github-authentication-token-expiration:[ \t]*(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:[ \t]*([+-]\d\d:?\d\d))?", response, re.IGNORECASE | re.MULTILINE)
    try:
        ends = datetime.strptime(f"{found[1]} {found[2] or '+0000'}", "%Y-%m-%d %H:%M:%S %z") if found else None
    except ValueError:
        ends = None
    if not ends:
        return "the token's expiry is unknown"
    left = ends - now
    when = f"the token expires {ends:%Y-%m-%d}"
    return f"warning: {when}, in {max(left.days, 0)} days" if left.total_seconds() <= EXPIRY_DAYS * 86400 else when


def token_reads(name: str, found: str, token: str, kind: str = "") -> Result:
    title = f"{name} {kind}token reads"
    done = _call(["gh", "api", "-i", f"repos/{found}"], token=token)
    if _status(done) != 200:
        return Result(title, False, f"the {kind or 'agent '}token can't read {found}: {_said(done)}")
    return Result(title, True, note=expiry(done.stdout, datetime.now(UTC)))


def token_pushes(name: str, path: Path, found: str, token: str) -> Result:
    done = _call(["git", "push", "--dry-run", "--no-verify", "origin", f"HEAD:refs/heads/{PROBE_BRANCH}"], path, token)
    return Result(f"{name} token pushes", done.returncode == 0, "" if done.returncode == 0 else f"the agent token can't push to {found}: {_said(done)}")


def git_uses_token(name: str, path: Path, token: str, kind: str = "") -> Result:
    """That a push would carry the token. With another credential, the dry run passes and tells you nothing."""
    title = f"{name} git uses the {kind}token"
    done = _call(["git", "remote", "get-url", "--push", "--all", "origin"], path)
    urls = done.stdout.split()
    if done.returncode != 0 or not urls:
        return Result(title, False, f"no push URL for origin: {_said(done)}")
    # No URL in what's said, as one can hold a password.
    if all(url.startswith("ssh://") or ("://" not in url and ":" in url) for url in urls):
        who = {"": "an agent's", "read-only ": "a read-only agent's", "Principal ": "the Principal's"}[kind]
        return Result(title, True, note=f"warning: {SSH_ORIGIN}, so {who} push uses your key and not the token, and the push check says nothing about it. Set an https URL to change that")
    if not all(url.startswith("https://") for url in urls):
        return Result(title, False, "origin's push URL isn't https, so the token isn't what pushes")
    for url in urls:
        filled = _call(["git", "credential", "fill"], path, token, f"url={url}\n\n")
        if f"password={token}" not in filled.stdout.splitlines():
            return Result(title, False, "git doesn't push with the agent token. Take any name, password or other host out of the push URL of origin")
    return Result(title, True)


def push_refused(name: str, path: Path, found: str, token: str, uses: Result) -> Result:
    """That GitHub itself refuses the read-only token a push. Another reason for a failure, or a push by another login, proves nothing."""
    title = f"{name} read-only token push refused"
    if SSH_ORIGIN in uses.note:
        return Result(title, True, note="warning: the push check proved nothing, as origin pushes over SSH")
    if not uses.ok:
        return Result(title, False, "not proved, as git doesn't push with the read-only token")
    done = _call(["git", "push", "--dry-run", "--no-verify", "origin", f"HEAD:refs/heads/{PROBE_BRANCH}"], path, token)
    if done.returncode == 0:
        return Result(title, False, f"the read-only token can push to {found}. Give it read access only")
    if re.search(r"returned error: 403|Permission to \S+ denied", done.stderr):
        return Result(title, True)
    return Result(title, False, f"can't tell whether GitHub refuses the push: {_said(done)}")


def token_writes(name: str, found: str, token: str, kind: str = "") -> Result:
    """That GitHub refuses what the token mustn't do. The empty body is invalid, so nothing is made where it's allowed."""
    allowed, unsure = [], []
    for what, path in OTHER_WRITES.items():
        done = _call(["gh", "api", "-i", "-X", "POST", f"repos/{found}/{path}", "--input", "-"], token=token, stdin="{}")
        status = _status(done)
        if status == 422 or 200 <= status < 300:  # past the permission check, to the body's
            allowed.append(what)
        elif status not in (403, 410):  # 410 is a repo with that turned off
            unsure.append(f"{what} ({status or _said(done)})")
    detail = f"the {kind or 'agent '}token can write {', '.join(allowed)} in {found}. Give it {'read access only' if kind else 'write access to contents only'}" if allowed else ""
    note = f"warning: can't tell whether the token can write {', '.join(unsure)} in {found}" if unsure else ""
    return Result(f"{name} {kind}token writes", not allowed, detail, note)


def _rules(found: str, base: str) -> subprocess.CompletedProcess[str]:
    return _call(["gh", "api", f"repos/{found}/rules/branches/{quote(base, safe='')}?per_page=100"])


def base_protected(name: str, found: str, base: str, rules: subprocess.CompletedProcess[str] | None = None) -> Result:
    """Asked with your login. Contents write lets the token push to the base and merge into it, unless GitHub's rules stop it."""
    title, branch = f"{name} base protection", quote(base, safe="")
    rules = rules or _rules(found, base)
    try:
        kinds = {rule["type"] for rule in json.loads(rules.stdout)} if rules.returncode == 0 else set()
    except (ValueError, TypeError, KeyError):
        kinds = set()
    if {"pull_request", "non_fast_forward"} <= kinds:
        return Result(title, True, note="a ruleset covers it. Its bypass actors aren't checked, so give it none")
    classic = _call(["gh", "api", f"repos/{found}/branches/{branch}/protection"])
    if classic.returncode == 0:
        try:
            gaps = classic_gaps(json.loads(classic.stdout))
        except (ValueError, TypeError, KeyError, AttributeError):
            return Result(title, True, note=f"warning: can't tell whether {base} is protected in {found}: GitHub's answer about its branch protection wasn't understood")
        weak = f"warning: the branch protection of {base} in {found} doesn't {', or '.join(gaps)}, so the agent token may push to it or merge into it. Add a ruleset that requires a pull request and blocks force pushes"
        return Result(title, True, note=weak if gaps else "")
    if rules.returncode != 0 or "HTTP 403" in classic.stderr:
        return Result(title, True, note=f"warning: can't tell whether {base} is protected in {found}: {_said(rules if rules.returncode else classic)}")
    return Result(title, True, note=f"warning: {base} in {found} isn't protected, so the agent token can push to it and merge into it. Add a ruleset that requires a pull request and blocks force pushes")


def ready_merges(name: str, found: str, base: str) -> Result:
    """Asked with your login. With auto-merge on and one approval or none needed, marking a draft ready can be the step that merges it."""
    title, branch = f"{name} marking ready", quote(base, safe="")
    settings = _call(["gh", "api", f"repos/{found}"])
    try:
        if settings.returncode == 0 and json.loads(settings.stdout)["allow_auto_merge"] is False:
            return Result(title, True)
    except (ValueError, TypeError, KeyError):
        pass  # a token without the rights gets no such field
    rules = _rules(found, base)
    classic = _call(["gh", "api", f"repos/{found}/branches/{branch}/protection"])
    needed = [0]
    try:
        if rules.returncode == 0:
            needed += [rule["parameters"]["required_approving_review_count"] for rule in json.loads(rules.stdout) if rule["type"] == "pull_request"]
        if classic.returncode == 0:
            needed.append((json.loads(classic.stdout).get("required_pull_request_reviews") or {}).get("required_approving_review_count", 0))
        if max(needed) >= 2:
            return Result(title, True)
    except (ValueError, TypeError, KeyError, AttributeError):
        pass  # not understood is no proof of a second approval
    return Result(title, True, note=f"warning: marking a draft ready may merge it in {found}, as auto_approve is on and doctor can't show that auto-merge is off or {base} needs two approvals")


def red_blocks(name: str, found: str, path: Path, base: str, merge: str, rules: subprocess.CompletedProcess[str] | None = None) -> Result:
    """Asked with your login, as the token may lack the right to read protection. A base with no required check lets a red PR merge."""
    title, branch = f"{name} required checks", quote(base, safe="")
    rules = rules or _rules(found, base)
    unsure = _said(rules) if rules.returncode else ""
    try:
        listed = json.loads(rules.stdout) if not unsure else []
        if not isinstance(listed, list):
            raise ValueError
        if any(rule["type"] in ("required_status_checks", "workflows") for rule in listed):
            return Result(title, True)
    except (ValueError, TypeError, KeyError):
        unsure = "GitHub's answer about its rulesets wasn't understood"
    classic = _call(["gh", "api", f"repos/{found}/branches/{branch}"])
    try:
        if classic.returncode == 0:
            body = json.loads(classic.stdout)
            checks = body["protection"]["required_status_checks"] if body["protected"] else {}
            if checks and (checks.get("contexts") or checks.get("checks")):
                return Result(title, True)
        else:
            unsure = unsure or _said(classic)
    except (ValueError, TypeError, KeyError, AttributeError):
        unsure = unsure or "GitHub's answer about its branch protection wasn't understood"
    if unsure:
        return Result(title, True, note=f"warning: can't tell whether {base} in {found} requires a check, asked with your login: {unsure}")
    if not any((path / ".github" / "workflows").glob("*.y*ml")):
        return Result(title, True, note=f"{found} has no workflow files, so no check can run on {base}")
    if merge == "admin":
        return Result(title, False, f"{base} in {found} requires no check, so merge = \"admin\" would merge a red PR. Require a check on {base}, or drop merge = \"admin\"")
    return Result(title, True, note=f"warning: {base} in {found} requires no check, so a red PR could merge. Require a check on {base}")


def branch_cleanup(name: str, found: str) -> Result:
    """Only warns, as an update rolls back when doctor fails. Only a plain false reads as off."""
    title = f"{name} merged branches"
    done = _call(["gh", "repo", "view", found, "--json", "deleteBranchOnMerge"])
    try:
        on = json.loads(done.stdout)["deleteBranchOnMerge"] if done.returncode == 0 else None
    except (ValueError, TypeError, KeyError):
        on = None
    if on is True:
        return Result(title, True)
    if on is False:
        return Result(title, True, note=f"warning: GitHub keeps a branch after its PR merges. To delete it, run: gh repo edit {found} --delete-branch-on-merge")
    return Result(title, True, note=f"warning: can't tell whether GitHub deletes {found}'s merged branches. {_said(done) if done.returncode else ''}".strip())


def classic_gaps(rule: dict[str, Any]) -> list[str]:
    """What classic branch protection leaves open. The token acts as you, so a rule that spares admins spares it."""
    kept = {
        "require a pull request": rule.get("required_pull_request_reviews") is not None,
        "block force pushes": rule["allow_force_pushes"]["enabled"] is False,
        "apply to admins": rule["enforce_admins"]["enabled"] is True,
    }
    return [what for what, holds in kept.items() if not holds]


def token_checks(name: str, path: Path, base: str, token: str, rules: subprocess.CompletedProcess[str] | None = None) -> Iterator[Result]:
    found = github_repo(path)
    if not found:
        yield Result(f"{name} token reads", False, f"{path} has no origin to check the agent token against")
        return
    yield token_reads(name, found, token)
    yield token_pushes(name, path, found, token)
    yield git_uses_token(name, path, token)
    yield token_writes(name, found, token)
    yield base_protected(name, found, base, rules)


def read_token_checks(name: str, path: Path, token: str) -> Iterator[Result]:
    found = github_repo(path)
    if not found:
        yield Result(f"{name} read-only token reads", False, f"{path} has no origin to check the read-only token against")
        return
    uses = git_uses_token(name, path, token, "read-only ")
    yield token_reads(name, found, token, "read-only ")
    yield uses
    yield push_refused(name, path, found, token, uses)
    yield token_writes(name, found, token, "read-only ")


LEAD_UNCHECKED = "merge, mark ready, branch update, rerun, filed work item, push under .github/workflows, new PR, reply, review, reads of issues, check runs and alerts"


def lead_token_checks(name: str, path: Path, token: str) -> Iterator[Result]:
    """What the Principal token does in a repo, by reads and a dry-run push. The actions with no call that can't act are named, not tried."""
    found = github_repo(path)
    if not found:
        yield Result(f"{name} Principal token reads", False, f"{path} has no origin to check the Principal token against")
        return
    yield token_reads(name, found, token, "Principal ")
    yield git_uses_token(name, path, token, "Principal ")
    push = _call(["git", "push", "--dry-run", "--no-verify", "origin", f"HEAD:refs/heads/{PROBE_BRANCH}"], path, token)
    yield Result(f"{name} Principal token pushes", push.returncode == 0, "" if push.returncode == 0 else f"the Principal token can't push to {found}: {_said(push)}")
    yield Result(f"{name} Principal token unchecked", True, note=f"not checked, as no call is safe: {LEAD_UNCHECKED}")


def lead_login(token: str) -> Result:
    """That a doctor run from the Principal says so, as its lines on your own login then describe the Principal token."""
    try:
        held = gh_login.ours(os.environ) and gh_login.callers_token() == token
    except (OSError, ValueError):  # an agent whose token file can't be read, so not the Principal
        held = False
    return Result("doctor login", True, note="warning: this doctor runs with the Principal token, so its checks on your own gh login describe the Principal token. Run it from your own shell" if held else "")


def token_file(path: Path, title: str = "agent token file") -> Result:
    try:
        shared = path.stat().st_mode & 0o077
    except OSError as failed:
        return Result(title, False, f"{path}: {failed.strerror}")
    return Result(title, True, note=f"warning: others can read {path}. Run chmod 600 on it" if shared else "")


def analysis_connectors(name: str, repo: dict[str, Any]) -> list[Result]:
    """A warning for each connector of investigate that blocks none of its write tools."""
    blocked = repo.get("analysis_deny", {})
    found = []
    for server in repo.get("analysis_mcp", []):
        listed = isinstance(blocked, dict) and server in blocked
        found.append(Result(f"{name} analysis connector {server}", True, note="" if listed else f"warning: analysis_deny names none of its write tools, so investigate can write through it. List them as analysis_deny = {{ \"{server}\" = [\"mcp__...\"] }}"))
    return found


def _repo(name: str, repo: dict[str, Any], jira: dict[str, str], used: list[dict[str, Any]], token: str = "", missing: Collection[str] = (), read: str = "", lead: str = "", names: dict[str, str] | None = None, say: Callable[[Result], Result] = lambda result: result, table_of: tuple[Result, list[dict[str, Any]]] | None = None) -> list[Result]:
    """A repo's checks, but its launch test. The pipelines it loads are added to used, so each model in them is checked once across repos."""
    path = Path(repo["path"]).expanduser()
    results = _Landed(say)
    results.append(Result(f"{name} checkout", (path / ".git").exists(), f"{path} isn't a git checkout"))
    if not results[0].ok:
        return results
    results.append(repo_trusted(name, path))
    results.append(Result(f"{name} git identity", Tools().identity_ok(path), "set user.name and user.email"))
    base = repo.get("base", "main")
    found = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"origin/{base}"], cwd=path, capture_output=True)
    results.append(Result(f"{name} base branch", found.returncode == 0, f"no origin/{base}"))
    named = [repo.get("pipeline", "ticket"), repo.get("review_pipeline", "review"), repo.get("reply_pipeline", "reply"), stand_in(repo, "medium", path, name), repo.get("ci_pipeline", "fix-ci"), repo.get("conflict_pipeline", "fix-conflict"), *(f"sweep-{sweep}" for sweep in repo.get("sweeps", {}))]
    named += [entry["pipeline"] for entry in repo.get("sources", []) if not bad_sources(name, repo) and "pipeline" in entry]
    results.extend(analysis_connectors(name, repo))
    shown, cells = table_of or profiles(name, repo, path)
    # A run loads these too, whatever the repo's config names.
    named += ["second-ai-review", "analysis", "fix-conflict"]
    prepares = [stand_in(repo, "large", path, name)]  # past new, whatever the size
    if shown.ok:
        prepares += [talks for size in SIZES for risk in RISKS if (talks := preparing(repo, size, risk, path, name)) != "none"]
    named = [renamed(pipeline, path, name) for pipeline in named + prepares]  # an old name checks the file it loads
    found, loaded = pipelines(name, path, named, prepares)
    used += [pipeline | {"repo": name} for pipeline in loaded + cells]
    results.extend([found, *old_pipelines(name, repo, path), *old_steps(name, path), left_out(name, path, named), shown, prompts(name, path, loaded), workflow(name, path), standards_in_use(name, path, base), worktree_files(name, path), repo_settings(name, path)])
    results.extend(source_checks(name, repo, jira, missing))
    results.extend(rating_labels_made(name, repo, names or {}, missing))
    if command := repo.get("commands", {}).get("preflight"):
        results.append(preflight(name, path, command))
    if autoapprove.on(name, repo):
        if GITHUB_HOST in missing:
            results.append(_skip(f"{name} marking ready", GITHUB_HOST))
        elif slugged := github_repo(path):
            results.append(ready_merges(name, slugged, base))
        else:
            results.append(Result(f"{name} marking ready", True, note=f"warning: can't tell whether marking a draft ready can merge it, as {path} has no GitHub origin"))
    rules = None
    if GITHUB_HOST in missing:
        results.append(_skip(f"{name} merged branches", GITHUB_HOST))
        results.append(_skip(f"{name} required checks", GITHUB_HOST))
    elif slugged := github_repo(path):
        rules = _rules(slugged, base)
        results.append(red_blocks(name, slugged, path, base, repo.get("merge", ""), rules))
        results.append(branch_cleanup(name, slugged))
    else:
        results.append(Result(f"{name} required checks", True, note=f"warning: can't tell whether {base} requires a check, as {path} has no GitHub origin"))
    if token:
        results.extend([_skip(f"{name} token checks", GITHUB_HOST)] if GITHUB_HOST in missing else token_checks(name, path, base, token, rules))
    if read:
        results.extend([_skip(f"{name} read-only token checks", GITHUB_HOST)] if GITHUB_HOST in missing else read_token_checks(name, path, read))
    if lead:
        results.extend([_skip(f"{name} Principal token checks", GITHUB_HOST)] if GITHUB_HOST in missing else lead_token_checks(name, path, lead))
    return results


def rating_labels_made(name: str, repo: dict[str, Any], names: dict[str, str], missing: Collection[str] = ()) -> list[Result]:
    """Warns where a repo on GitHub lacks a size or risk label. Jira's labels are free text and a folder has none."""
    if bad_sources(name, repo) or not repo.get("needs_labels", True) or not any(table.get("provider", table.get("source")) == "github" for table in repo.get("sources", [repo])):
        return []
    title = f"{name} size and risk labels"
    if GITHUB_HOST in missing:
        return [_skip(title, GITHUB_HOST)]
    try:
        found = {label["name"] for label in run_json("gh", "label", "list", "--limit", "1000", "--json", "name", cwd=Path(repo["path"]).expanduser())}
    except (ToolError, OSError, KeyError, ValueError, TypeError) as failed:
        return [Result(title, True, note=f"warning: can't list the labels: {failed}")]
    wanted = PrepareSource(None, names)  # type: ignore[arg-type]  # only names labels
    lacking = [label for size, risk in zip(SIZES, RISKS, strict=True) for label in wanted.rating(size, risk) if label not in found]
    return [Result(title, True, note=f"warning: no label {', '.join(lacking)}. No work starts on a work item without one of each" if lacking else "")]


def source_checks(name: str, repo: dict[str, Any], jira: dict[str, str], missing: Collection[str] = ()) -> list[Result]:
    """One result for each of the repo's sources."""
    if wrong := bad_sources(name, repo):
        return [Result(f"{name} source", False, wrong)]
    if "sources" not in repo:
        return [source_check(name, repo, jira, missing)]
    listed = MultiSource(name, repo, jira)
    return [source_check(name, table, jira, missing, f"{name} source {prefix}") for prefix, table in listed.tables.items()]


def source_check(name: str, repo: dict[str, Any], jira: dict[str, str], missing: Collection[str] = (), title: str = "") -> Result:
    title = title or f"{name} source"
    host = {"github": GITHUB_HOST, "jira": jira_host(jira)}.get(repo.get("source", ""), "")
    if host in missing:
        return _skip(title, host)
    try:
        source = make_source(name, repo, jira)
        if "provider" in repo and (gone := folder_gone(source)):
            return Result(title, False, gone)
        who = f", as {source.login()}" if isinstance(source, JiraSource) else ""
        if isinstance(source, JiraSource) and (unknown := source.unknown_resolutions()):
            return Result(title, False, f"[jira.moves] names resolutions Jira doesn't have: {', '.join(unknown)}")
        return Result(title, True, note=f"{len(source.ready())} ready{who}")
    except (ToolError, OSError, KeyError, ValueError) as stop:
        return Result(title, False, str(stop))


FULL = 0.8  # of the inodes or of the space


def _tmpfs(folder: Path) -> bool:
    """Whether the folder sits on a filesystem held in memory, from the mount table. False where it can't be read."""
    try:
        mounts = [line.split()[1:3] for line in Path("/proc/self/mounts").read_text(encoding="utf-8").splitlines() if len(line.split()) > 2]
    except OSError:
        return False
    here = str(folder.resolve())
    held = [(where, kind) for where, kind in mounts if here == where or here.startswith(where.rstrip("/") + "/")]
    return max(held, default=("", ""), key=lambda found: len(found[0]))[1] == "tmpfs"


def other_server() -> Result:
    """Warns when doctor runs inside a herdr server other than the one workshop's calls go to, as that is the one named session whose runs workshop can't see."""
    ours, here = herdr_socket(), os.environ.get("HERDR_SOCKET_PATH", "")
    if not here or here == ours:
        return Result("herdr session", True)
    return Result("herdr session", True, note=f"warning: this shell is in a herdr server at {here}, but workshop uses {ours}. To run on this one, set herdr_socket = \"{here}\" in the config, with no run in progress. `herdr session list` shows each server's path.")


def up_to_date(checkout: Path = updates.CHECKOUT, store: Store | None = None) -> Result:
    """Warns when `main` has commits this install lacks, an update cut off included. A look that fails stops no run."""
    try:
        missing = updates.missing(checkout, updates.since(store, checkout) if store else "HEAD")
    except STOPS as failed:
        return Result("workshop version", True, note=f"skipped: {failed}", skipped=True)
    return Result("workshop version", True, note=f"warning: {len(missing)} behind main: {'; '.join(missing)}. To install: workshop update" if missing else "")


def temp_space(folder: Path, statvfs: Callable[[Path], os.statvfs_result] = os.statvfs) -> Result:
    """Warns before temp files fill their filesystem, as they did on 2026-12-17, when /tmp ran out of inodes at 2% of its space and a run's qa failed with 'No space left on device'. A filesystem with no inode count, as some have, is judged by space alone."""
    name = f"{folder} space"
    try:
        found = statvfs(folder)
    except OSError as unread:
        return Result(name, True, note=f"skipped: {unread}", skipped=True)
    inodes = (found.f_files - found.f_ffree) / found.f_files if found.f_files else None
    space = (found.f_blocks - found.f_bfree) / found.f_blocks if found.f_blocks else None
    if not any(used is not None and used > FULL for used in (inodes, space)):
        return Result(name, True)
    figures = " and ".join(f"{label} {used:.0%} used" for label, used in (("inodes", inodes), ("space", space)) if used is not None)
    fix = " It is held in memory: set CLAUDE_CODE_TMPDIR in the env of ~/.claude/settings.json to a folder on disk." if _tmpfs(folder) else ""
    return Result(name, True, note=f"warning: {folder} is over {FULL:.0%} full: {figures}. A run's agents' scratchpads go when it ends, but those of earlier runs stay until you remove them.{fix}")


def trusted(path: Path) -> bool:
    """Whether Claude Code trusts the folder, or one above it. Only reads its config."""
    found = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home())) / ".claude.json"
    try:
        projects = json.loads(found.read_text(encoding="utf-8")).get("projects", {})
    except (OSError, ValueError):
        projects = {}
    # Claude Code records the real path, and the install records the run folder as written.
    return any(projects.get(str(folder), {}).get("hasTrustDialogAccepted") for each in (path, Path(os.path.realpath(path))) for folder in (each, *each.parents))


def repo_trusted(name: str, path: Path) -> Result:
    """An untrusted checkout stops a run's first agent at Claude Code's trust question."""
    return Result(f"{name} checkout trusted", trusted(path), f"Claude Code will ask before an agent may use {path}, which stops the run. cd {path} && claude, accept, then /exit")


def run_folder(runs: Path) -> Result:
    """Each run's agent gets a folder under runs with --add-dir. An untrusted one stops it at Claude Code's trust question."""
    return Result("run folder trusted", trusted(runs), f"Claude Code will ask before each run's agent may use {runs}, which stops the run. Run the install again, or cd {runs} && claude, accept, then /exit")


def pending_writes(runs: Path) -> Result:
    """Work item comments and moves the source hasn't taken yet."""
    path = runs.parent / PENDING
    try:
        found = json.loads(path.read_text(encoding="utf-8"))["writes"] if path.exists() else []
    except (OSError, ValueError, KeyError) as unread:
        return Result("work item writes", False, f"{path} can't be read: {unread}")

    def listed(entries: list[dict[str, Any]]) -> str:
        return "; ".join(f"{e['repo']}/{e['key']} {'a comment' if e['kind'] == 'comment' else 'the move to ' + e['move']}, {e['tries']} tries: {e['reason'] or 'waiting its turn'}" for e in entries)

    if gone := [e for e in found if e["gave_up"]]:
        return Result("work item writes", False, f"given up, and tried again with the work item's next write: {listed(gone)}")
    return Result("work item writes", True, note=f"still retrying: {listed(found)}" if found else "")


def quarantined(cfg: dict[str, Any], runs: Path) -> Result:
    """The quarantined work items: those logged as such that still have the label, where their source has labels."""
    listed = []
    history = Store(runs.parent).history() if (runs.parent / "events.jsonl").exists() else []  # a Store makes its folder, and doctor writes nothing
    for (name, key), event in standing(history).items():
        if name not in cfg["repos"]:
            continue
        unsure = ""
        try:
            source = make_source(name, cfg["repos"][name], cfg.get("jira", {}))
            label = getattr(owner(source, key)[0], "label", "")  # a folder of intent files has none, so its quarantine stands as logged
            if label and label_for(label) not in source.labels(key):
                continue
        except STOPS as failed:
            unsure = f" (label not checked: {failed})"
        stops = "; ".join(reason.strip().partition("\n")[0] for reason in event["reasons"])
        listed.append(f"{name}/{key} after {event['runs']} failed runs{unsure}: {stops}")
    return Result("quarantined work items", True, note=". ".join(listed))


def _probe(cfg: dict[str, Any], runs: Path, broken: list[str], token: str, read: str, lead: str) -> Result:
    """The probe on the first configured repo, once the tools it needs are known to work."""
    if broken:
        return Result("probe", False, f"fix these checks first: {', '.join(broken)}")
    name, repo = next(iter(cfg["repos"].items()))
    return probe_run(Path(repo["path"]).expanduser(), name, repo.get("base", "main"), runs, token, read, lead)


def _repos(cfg: dict[str, Any], say: Callable[[Result], Result], tables: dict[str, tuple[Result, list[dict[str, Any]]]], token: str, missing: Collection[str], read: str, lead: str) -> dict[str, tuple[list[Result], list[dict[str, Any]]]]:
    """Each repo's checks and the pipelines it loaded, a few repos side by side."""

    def check(name: str, repo: dict[str, Any]) -> tuple[list[Result], list[dict[str, Any]]]:
        found = _Landed(say)
        used: list[dict[str, Any]] = []
        if "auto_approve" in repo:
            wrong = autoapprove.bad(name, repo)
            found.append(Result(f"{name} auto_approve", not wrong, wrong))
        rest = _repo(name, repo, cfg.get("jira", {}), used, token, missing, read, lead, cfg.get("backlog"), say, tables.get(name))
        return [*found, *rest], used

    with ThreadPoolExecutor(REPOS_AT_ONCE) as pool:
        try:
            jobs = {name: pool.submit(check, name, repo) for name, repo in cfg["repos"].items()}
            for job in as_completed(jobs.values()):
                job.result()
        except BaseException:
            halt()  # a worker gets no Ctrl-C, so what it started is killed from here
            pool.shutdown(cancel_futures=True)
            HALT.clear()
            raise
    return {name: job.result() for name, job in jobs.items()}


OLD_KEYS = {"pause_new_at": "hold_new_at", "pause_steps_at": "hold_steps_at", "independent_review": "second_ai_review"}


def old_keys(cfg: dict[str, Any], where: str = "") -> Iterator[str]:
    """Each key with an old name, which nothing reads. It gives the key and never its value."""
    for key, value in cfg.items():
        if key in OLD_KEYS:
            yield f"`{where}{key}` to `{OLD_KEYS[key]}`"
        elif isinstance(value, dict):
            yield from old_keys(value, f"{where}{key}.")


def doctor(cfg: dict[str, Any], launch: bool = True, runs: Path | None = None, token: str = "", probe: bool = False, read: str = "", lead: str = "", say: Callable[[Result], None] = lambda result: None) -> list[Result]:
    """Every check's result. Each is also given to say as it lands, one at a time."""
    # A command's output or an agent's screen can show the token, and a report mustn't.
    hide = [t for t in (token, read, lead) if t]
    saying = threading.Lock()

    def show(result: Result) -> Result:
        result = replace(result, detail=_hidden(result.detail, hide), note=_hidden(result.note, hide))
        with saying:
            if HALT.is_set():
                raise _Halted
            say(result)
        return result

    results = _Landed(show)
    results.extend(_tools())
    results.extend(_scanners())
    if old := list(old_keys(cfg)):
        results.append(Result("config keys", False, f"config.toml has old names, which workshop ignores. Rename {', '.join(old)}"))
    results.append(settings_check("your Claude settings", claude_settings()))
    results.extend(temp_space(Path(folder)) for folder in dict.fromkeys(["/tmp", temp_folder()]) if folder)
    if token:
        results.append(token_file(Path(cfg["github"]["agent_token_file"]).expanduser()))
    if read:
        results.append(token_file(Path(cfg["github"]["read_only_token_file"]).expanduser(), "read-only token file"))
        if not token:
            results.append(Result("builder token", True, note="warning: no agent_token_file is set, so builders use your full gh login"))
    if lead:
        results.extend([token_file(Path(cfg["github"]["lead_token_file"]).expanduser(), "Principal token file"), lead_login(lead)])
    if runs:
        results.append(run_folder(runs))
    broken = [r.name for r in results if not r.ok]
    # After broken, as a host that doesn't resolve stops only the checks that need it.
    missing = unresolved(hosts(cfg))
    results.append(Result("name resolution", not missing, dns_failure(missing) if missing else ""))
    if not broken:
        results.append(_skip("gh login", GITHUB_HOST) if GITHUB_HOST in missing else _try("gh login", "gh", "auth", "status"))
        results.append(_try("herdr server", "herdr", "workspace", "list"))
        broken = [r.name for r in results[-1:] if not r.ok]
        results.append(other_server())
    results.append(_skip("workshop version", GITHUB_HOST) if GITHUB_HOST in missing else up_to_date(store=Store(runs.parent) if runs and runs.is_dir() else None))
    if missing:
        broken.append("name resolution")
    if runs:
        results.append(pending_writes(runs))  # after broken, as a write given up on blocks no other check
        results.append(quarantined(cfg, runs))
    for skill in dict.fromkeys(prose_skill(repo) for repo in ("", *cfg["repos"])):
        results.append(prose_skill_check(skill))
    paths = {name: Path(repo["path"]).expanduser() for name, repo in cfg["repos"].items() if "path" in repo}
    full = {name: profiles(name, cfg["repos"][name], path) for name, path in paths.items() if (path / ".git").exists()}
    common, cut = common_profiles({name: found for name, (found, _) in full.items()})
    if common:
        results.append(common)
    checked = _repos(cfg, show, {name: (cut[name], cells) for name, (_, cells) in full.items()}, token, missing, read, lead)
    used: list[dict[str, Any]] = []
    ordered = list(results)  # in the repos' own order, whichever finished first
    for name, repo in cfg["repos"].items():
        found, loaded = checked[name]
        ordered += found
        used += loaded
        # One at a time and on this thread, as each starts a real agent and has to clean up on Ctrl-C.
        if launch and name in paths and (paths[name] / ".git").exists():
            ordered.append(show(launch_test(paths[name], name, repo.get("base", "main"), token, read, lead)))
    later = _Landed(show)
    later.extend(models(used, launch, token))
    if runs:
        later.extend(trials(used, runs.parent / "events.jsonl"))
    later.extend(Result(f"scorer {name}", False, why) for name, why in scorers(cfg)[1].items())
    found, bad = publishers(cfg)
    later.extend(Result(f"publisher {name}", False, why) for name, why in bad.items())
    for name, publisher in found.items():
        said = publisher_warnings(publisher, runs.parent if runs else None)
        warned = said.startswith("warning:")
        later.append(Result(f"publisher {name}", not said or warned, "" if warned else said, said if warned else ""))
    if probe:
        later.append(_probe(cfg, runs or Path("runs"), broken, token, read, lead))
    later.extend(features.doctor_results(cfg))
    return ordered + later
