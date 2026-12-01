"""Finds what would stop a run before it spends any tokens."""

import fnmatch
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .cost import NOTICE
from .engine import AFTER_MERGE_STEP, RESTACK_STEP
from .pipeline import EFFORT, PipelineError, load, pipeline_source, prompt_dirs, prompts_of, shipped, workflow_source
from .shell import ToolError, run
from .sources import JiraSource, make_source
from .tools import LOCAL_SETTINGS, PREFLIGHT_SECONDS, Tools, agent_settings, claude_settings, script, slug

TOOLS = ("git", "gh", "wt", "herdr", "claude")
LAUNCH_TIMEOUT_MS = "60000"
RANK = ("haiku", "sonnet", "opus", "fable")  # model aliases, weakest first
CHOSEN_BY_CLAUDE = ("best", "default", "opusplan")  # names that don't say which model answers
NOTICE_WAIT = 60  # seconds for a background command's notice, which comes after the agent first goes quiet
# The background command is there so the transcript holds the fields that say work is still running.
LAUNCH_PROMPT = "Run `sleep 10` with the Bash tool, with run_in_background set to true. Don't wait for it or check on it: end your turn. When you're told it has finished, reply with the single word ready."
NOT_PROBED = "stopping a task, background agents and a notice taken up mid-turn aren't checked"


@dataclass
class Result:
    name: str
    ok: bool
    detail: str = ""  # why it failed
    note: str = ""  # what to know when it didn't


def _tools() -> list[Result]:
    return [Result(f"tool {t}", shutil.which(t) is not None, "not on PATH") for t in TOOLS]


def _try(name: str, *argv: str) -> Result:
    done = subprocess.run(argv, capture_output=True, text=True)
    lines = (done.stderr or done.stdout).strip().splitlines()
    return Result(name, done.returncode == 0, lines[-1] if lines and done.returncode else "")


def launch_test(repo: Path, name: str, base: str) -> Result:
    """Start a real agent where a run would, so first-launch prompts show up here and not at 3am."""
    title = f"launch {name}"
    branch = f"workshop-doctor-{slug(name)}"
    agent = f"ws-doctor-{slug(name)}"
    path = None
    pane = ""
    settings = Path(tempfile.mkdtemp(prefix="workshop-doctor-"))
    try:
        # Through wt, so it's the kind of worktree a run gets, in the same place.
        path = Tools().worktree(repo, branch, base)
        pane = Tools().workspace(path, f"doctor {name}")
        started = time.time()
        Tools().start_agent(agent, pane, path, work=path, base=base, effort=EFFORT, ttl="1h", flag=settings / f"{agent}.json")  # the flags a run's own agent gets
        run("herdr", "agent", "prompt", agent, LAUNCH_PROMPT, "--wait", "--timeout", LAUNCH_TIMEOUT_MS)
        if Tools().agent_status(agent) == "blocked":
            return Result(title, False, f"agent is blocked: {Tools().screen(pane)}")
        if problem := unguarded(path, pane, started, base):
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


def unguarded(work: Path, pane: str, since: float, base: str) -> str:
    """What a launched agent is missing of the deny list, or has of connectors it wasn't given."""
    wanted = set(agent_settings(work, base=base)["permissions"]["deny"])
    kept = json.loads(Tools().local_settings(work) or "{}")
    for where, settings in (("its process", Tools().launched_settings(pane)), (LOCAL_SETTINGS, kept)):
        if missing := wanted - set(settings.get("permissions", {}).get("deny", [])):
            return f"the deny list is missing from {where}: {', '.join(sorted(missing))}"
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


def workflow(name: str, path: Path) -> Result:
    """Which workflow.md the repo's agents get, so a file in the wrong folder shows by its absence."""
    file = workflow_source(path, name)
    return Result(f"{name} workflow", True, note=str(file) if file else "workshop's own")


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
        process = subprocess.Popen(["sh", "-c", script(command)], cwd=path, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            code: int | None = process.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            code = None
        finally:
            if process.poll() is None:  # the whole group, also on Ctrl-C, which doesn't reach its session
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        log.seek(0)
        lines = log.read().decode(errors="replace").strip().splitlines()
    if code == 0:
        return Result(title, True)
    what = f"didn't finish in {limit:g} seconds" if code is None else f"exit {code}"
    return Result(title, False, f"{what}: {lines[-1].strip()}" if lines else what)


def settings_check(title: str, found: Any) -> Result:
    """Settings that quietly change how an agent runs."""
    found = found if isinstance(found, dict) else {}
    rules = found.get("permissions")
    said = []
    if found.get("model") in ("opusplan", "opusplan[1m]"):
        said.append(f"model is {found['model']}, which is Sonnet outside plan mode, so a step that names no model quietly runs on Sonnet")
    if isinstance(rules, dict) and rules.get("defaultMode") == "plan":
        said.append("permissions.defaultMode is plan, which stops an agent at \"Claude has written up a plan\"")
    return Result(title, True, note=f"warning: {'; '.join(said)}" if said else "")


def repo_settings(name: str, path: Path) -> Result:
    try:
        found = json.loads((path / ".claude" / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        found = {}
    return settings_check(f"{name} Claude settings", found)


def models(loaded: list[dict[str, Any]], launch: bool) -> list[Result]:
    """That each model and advisor a step names is yours to use, and that no advisor is weaker than its step's model."""
    named: dict[str, dict[str, None]] = {}
    weaker: dict[str, str] = {}
    for pipeline in [*loaded, {"name": "workshop", "steps": [RESTACK_STEP, AFTER_MERGE_STEP]}]:
        for step in pipeline["steps"]:
            if step["kind"] != "agent":
                continue
            where = f"{pipeline['name']}.{step['id']}"
            for key in ("model", "advisor"):
                if step.get(key):
                    named.setdefault(step[key], {})[where] = None
            model, advisor = (str(step.get(key, "")).removesuffix("[1m]") for key in ("model", "advisor"))
            if model in RANK and advisor in RANK and RANK.index(advisor) < RANK.index(model):
                weaker[where] = f"warning: advisor {advisor} ranks below the step's model {model}, so Claude Code drops it without a word"
    results = [Result(f"advisor {where}", True, note=note) for where, note in weaker.items()]
    if not launch:
        return [*results, Result("models", True, note="not probed under --no-launch")]
    return [*results, *(probe(model, list(steps)) for model, steps in named.items())]


def probe(model: str, steps: list[str]) -> Result:
    """One short call, as Claude Code can't list what your plan has."""
    title, wanted = f"model {model}", model.removesuffix("[1m]")
    used = f"named by {', '.join(steps)}"
    try:
        answered = [found.removesuffix("[1m]") for found in Tools().claude("Reply with the single word ready.", model, ["Read"])["models"]]
    except (ToolError, KeyError) as stop:
        return Result(title, False, f"{used}: {stop}")
    # An org can restrict a model, and Claude Code then starts another one without failing.
    ok = wanted in CHOSEN_BY_CLAUDE or any(wanted in found if wanted in RANK else re.fullmatch(re.escape(wanted) + r"(-\d{8})?", found) for found in answered)
    return Result(title, ok, "" if ok else f"{used}: {', '.join(answered) or 'no model'} answered instead", used if ok else "")


def pipelines(name: str, path: Path, named: list[str]) -> tuple[Result, list[dict[str, Any]]]:
    """Every pipeline the repo runs, and where each one comes from, so a file in the wrong folder shows."""
    loaded, broken = [], []
    for pipeline in dict.fromkeys(named):
        try:
            loaded.append(load(pipeline, path, name))
        except (PipelineError, OSError) as stop:
            broken.append(str(stop))
    mine = [f"{n} from {where}" for n in dict.fromkeys(named) if (where := pipeline_source(n, path, name)) != "workshop"]
    return Result(f"{name} pipelines", not broken, "; ".join(broken), ", ".join(mine) or "workshop's own"), loaded


def _repo(name: str, repo: dict[str, Any], jira: dict[str, str], launch: bool, used: list[dict[str, Any]]) -> list[Result]:
    """A repo's checks. The pipelines it loads are added to used, so each model in them is checked once across repos."""
    path = Path(repo["path"]).expanduser()
    results = [Result(f"{name} checkout", (path / ".git").exists(), f"{path} isn't a git checkout")]
    if not results[0].ok:
        return results
    results.append(Result(f"{name} git identity", Tools().identity_ok(path), "set user.name and user.email"))
    base = repo.get("base", "main")
    found = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"origin/{base}"], cwd=path, capture_output=True)
    results.append(Result(f"{name} base branch", found.returncode == 0, f"no origin/{base}"))
    named = [repo.get("pipeline", "ticket"), repo.get("review_pipeline", "review"), repo.get("reply_pipeline", "reply"), repo.get("prepare_pipeline", "prepare"), repo.get("medium_pipeline", "prepare-medium"), repo.get("ci_pipeline", "fix-ci"), repo.get("conflict_pipeline", "fix-conflict"), *(f"sweep-{sweep}" for sweep in repo.get("sweeps", {}))]
    found, loaded = pipelines(name, path, named)
    used += loaded
    results += [found, prompts(name, path, loaded), workflow(name, path), worktree_files(name, path), repo_settings(name, path)]
    results.append(source_check(name, repo, jira))
    if command := repo.get("commands", {}).get("preflight"):
        results.append(preflight(name, path, command))
    if launch:
        results.append(launch_test(path, name, base))
    return results


def source_check(name: str, repo: dict[str, Any], jira: dict[str, str]) -> Result:
    try:
        source = make_source(name, repo, jira)
        who = f", as {source.login()}" if isinstance(source, JiraSource) else ""
        if isinstance(source, JiraSource) and (unknown := source.unknown_resolutions()):
            return Result(f"{name} source", False, f"[jira.moves] names resolutions Jira doesn't have: {', '.join(unknown)}")
        return Result(f"{name} source", True, note=f"{len(source.ready())} ready{who}")
    except (ToolError, OSError, KeyError, ValueError) as stop:
        return Result(f"{name} source", False, str(stop))


def run_folder(runs: Path) -> Result:
    """Each run's agent gets a folder under runs with --add-dir. An untrusted one stops it at Claude Code's trust question."""
    found = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home())) / ".claude.json"
    try:
        projects = json.loads(found.read_text(encoding="utf-8")).get("projects", {})
    except (OSError, ValueError):
        projects = {}
    trusted = any(projects.get(str(folder), {}).get("hasTrustDialogAccepted") for folder in (runs, *runs.parents))
    return Result("run folder trusted", trusted, f"Claude Code will ask before each run's agent may use {runs}, which stops the run. Run the install again, or cd {runs} && claude, accept, then /exit")


def doctor(cfg: dict[str, Any], launch: bool = True, runs: Path | None = None) -> list[Result]:
    results = [*_tools(), settings_check("your Claude settings", claude_settings())]
    if runs:
        results.append(run_folder(runs))
    if all(r.ok for r in results):
        results.append(_try("gh login", "gh", "auth", "status"))
        results.append(_try("herdr server", "herdr", "workspace", "list"))
    used: list[dict[str, Any]] = []
    for name, repo in cfg["repos"].items():
        results += _repo(name, repo, cfg.get("jira", {}), launch, used)
    return [*results, *models(used, launch)]

