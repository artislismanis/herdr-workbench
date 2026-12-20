"""Whether the installed workshop is behind its repo's `main`, and the move to its tip."""

import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from .backlog import github_repo
from .engine_base import FAILED_CHECKS, PASSED_CHECKS, STOPS, ci_state
from .shell import ToolError, Unanswered, run
from .store import Store
from .tools import Tools

STATE = "workshop-update.json"
EVERY = 86400
CHECKOUT = Path(__file__).resolve().parents[3]
LINK = Path.home() / ".local/bin/workshop"
INSTALLED = "Installed"
INSTALL_SECONDS, DOCTOR_SECONDS = 900, 300


def missing(checkout: Path) -> list[str]:
    """The title of each commit on `main` that isn't installed, newest first."""
    run("git", "-C", str(checkout), "fetch", "--quiet", "origin", "main", timeout=60)
    return run("git", "-C", str(checkout), "log", "--format=%s", "HEAD..origin/main").splitlines()


def look(store: Store, checkout: Path = CHECKOUT, clock: Callable[[], float] = time.time) -> None:
    """Once a day, and again after an install. A failed look keeps the last answer and waits a day too, as the timer comes every few minutes."""
    last = store.read(STATE)
    try:
        head = run("git", "-C", str(checkout), "rev-parse", "HEAD").strip()
        if head == last.get("head") and clock() - last["looked"] < EVERY:
            return
        found = last.get("missing", []) if head == last.get("head") else []
        try:
            found = missing(checkout)
        finally:
            store.write(STATE, {"looked": clock(), "head": head, "missing": found})
    except STOPS as failed:
        print(f"Couldn't look for a newer workshop: {failed}")


def attempt(argv: list[str], cwd: Path, timeout: float) -> str:
    """What a command that failed said, or nothing where it passed."""
    try:
        done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as failed:
        return f"{argv[0]}: {failed}"
    return "" if done.returncode == 0 else (done.stdout + done.stderr).strip()


def git(checkout: Path, *argv: str) -> str:
    return run("git", "-C", str(checkout), *argv).strip()


def guard_clone(checkout: Path, link: Path) -> None:
    """Refuses unless the checkout is the installed copy, on `main` with nothing of its own."""
    entry = checkout / "plugins/workshop/bin/workshop"
    if link.resolve() != entry.resolve():
        raise ToolError(f"{checkout} isn't the installed workshop, which is {link.resolve()}. Run workshop update from the installed copy.")
    branch = git(checkout, "branch", "--show-current")
    if not branch:
        raise ToolError(f"{checkout} is on a detached HEAD, so nothing was updated. Go back to main with: git -C {checkout} checkout main")
    if branch != "main":
        raise ToolError(f"{checkout} is on branch {branch}, not main, so nothing was updated.")
    if git(checkout, "status", "--porcelain"):
        raise ToolError(f"{checkout} has local changes or untracked files, so nothing was updated.")


def guard_agents(store: Store, tools: Tools) -> None:
    """Refuses while any agent of any run is working, whatever the run's own status."""
    for found in store.all():
        if found.status == "done":
            continue
        for agent in dict.fromkeys(name for name in (found.agent, found.step_agent) if name):
            try:
                said = tools.agent_status(agent)
            except Unanswered as unsure:
                raise ToolError(f"Not updating: {unsure}") from unsure
            if said in ("working", "blocked"):
                raise ToolError(f"Not updating: {found.repo}/{found.key} has an agent at work ({agent}).")


def guard_checks(tools: Tools, checkout: Path, sha: str) -> None:
    """Refuses unless the commit's checks have run and all passed."""
    if not (repo := github_repo(checkout)):
        raise ToolError(f"Not updating: can't tell the GitHub repo of {checkout} from its origin.")
    checks = tools.commit_checks(repo, sha)
    if (state := ci_state(checks)) == "passed":
        return
    if state == "none":
        raise ToolError(f"Not updating: main at {sha[:7]} has no checks yet.")
    named = [c["name"] for c in checks if c["state"] in FAILED_CHECKS] if state == "failed" else [c["name"] for c in checks if c["state"] not in (*FAILED_CHECKS, *PASSED_CHECKS)]
    raise ToolError(f"Not updating: main at {sha[:7]} has {'a red' if state == 'failed' else 'a running'} check: {', '.join(named)}.")


def go_back(checkout: Path, old: str, new: str, why: str) -> None:
    """Puts the clone back on `main` at the commit it came from, and installs that. Nothing here loads code from the new commit."""
    try:
        git(checkout, "reset", "--keep", old)
    except ToolError as stuck:
        raise ToolError(f"{why} Going back to {old[:7]} failed too: {stuck}. The clone is at {new[:7]}.") from stuck
    if again := attempt([str(checkout / "install.sh")], checkout, INSTALL_SECONDS):
        raise ToolError(f"{why} Going back to {old[:7]} installed nothing either: {again}. The clone is at {old[:7]}, from {new[:7]}.")
    raise ToolError(f"{why} Went back to {old[:7]} and installed it.")


def update(store: Store, tools: Tools, checkout: Path = CHECKOUT, link: Path = LINK, clock: Callable[[], float] = time.time) -> str:
    """Moves the installed clone to the tip of `main`, and installs it. Needs the lock held: no tick may start an agent meanwhile."""
    guard_clone(checkout, link)
    run("git", "-C", str(checkout), "fetch", "--quiet", "origin", "main", timeout=60)
    old, new = git(checkout, "rev-parse", "HEAD"), git(checkout, "rev-parse", "origin/main")
    if old == new:
        return f"Nothing to update: the installed workshop is at main, {new[:7]}."
    if subprocess.run(["git", "-C", str(checkout), "merge-base", "--is-ancestor", old, new]).returncode:
        raise ToolError(f"{checkout} has commits of its own on main, so nothing was updated.")
    guard_agents(store, tools)
    guard_checks(tools, checkout, new)
    git(checkout, "merge", "--ff-only", new)
    if bad := attempt([str(checkout / "install.sh")], checkout, INSTALL_SECONDS):
        go_back(checkout, old, new, f"The install of {new[:7]} failed: {bad}.")
    if bad := attempt([str(checkout / "plugins/workshop/bin/workshop"), "doctor", "--no-launch"], checkout, DOCTOR_SECONDS):
        lines = [line for line in bad.splitlines() if line.startswith("FAIL")] or [bad]
        go_back(checkout, old, new, f"The doctor failed on {new[:7]}: {'; '.join(lines)}.")
    store.write(STATE, {"looked": clock(), "head": new, "missing": []})
    return f"{INSTALLED} {new[:7]}: {'; '.join(git(checkout, 'log', '--format=%s', f'{old}..{new}').splitlines())}."
