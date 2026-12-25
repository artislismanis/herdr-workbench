"""Whether the installed workshop is behind its repo's `main`, and the move to its tip."""

import os
import re
import subprocess
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

from .backlog import github_repo
from .engine_base import FAILED_CHECKS, PASSED_CHECKS, STOPS, ci_state
from .shell import ToolError, Unanswered, _run_bounded, run
from .store import Store
from .tools import Tools, tracking_ref, tracking_refspec

STATE = "workshop-update.json"
INSTALLED_STATE = "workshop-installed.json"
EVERY = 86400
CHECKOUT = Path(__file__).resolve().parents[3]
LINK = Path.home() / ".local/bin/workshop"
INSTALLED = "Installed"
FETCH_SECONDS, INSTALL_SECONDS, DOCTOR_SECONDS = 60, 900, 300
UNDO_TRIES = 4
ORIGIN_MAIN = tracking_ref("main")  # by its full name, as a tag can be named `origin/main`
LOCKED = re.compile(r"\.lock': File exists")


class Waiting(ToolError):
    """A refusal the tick tries again, with no notice."""


class DoctorFailed(ToolError):
    """The doctor failed on the new commit, and the clone went back to the one before and installed it."""

    def __init__(self, said: str, lines: list[str]) -> None:
        super().__init__(said)
        self.lines = lines


def ancestor(checkout: Path, old: str, new: str) -> bool:
    return not subprocess.run(["git", "-C", str(checkout), "merge-base", "--is-ancestor", old, new], capture_output=True).returncode


def since(store: Store, checkout: Path) -> str:
    """Where the commits not installed start: the commit last installed in full where the clone is past it, else the clone's own commit. A clone updated by hand and installed then counts as behind until the next `workshop update` records it."""
    head = run("git", "-C", str(checkout), "rev-parse", "HEAD").strip()
    recorded = store.read(INSTALLED_STATE).get("commit", "")
    if recorded and recorded != head and ancestor(checkout, recorded, head):
        return recorded
    return head


def fetch(checkout: Path) -> None:
    run("git", "-C", str(checkout), "fetch", "--quiet", "origin", tracking_refspec("main"), timeout=FETCH_SECONDS)


def behind(checkout: Path) -> str:
    """The tip of `origin/main` as last fetched, where `HEAD` lacks it, else nothing."""
    tip = git(checkout, "rev-parse", ORIGIN_MAIN)
    return "" if ancestor(checkout, tip, "HEAD") else tip


def missing(checkout: Path, base: str = "HEAD") -> list[str]:
    """The title of each commit on `main` after `base` that isn't installed, newest first."""
    fetch(checkout)
    return run("git", "-C", str(checkout), "log", "--format=%s", f"{base}..{ORIGIN_MAIN}").splitlines()


def look(store: Store, checkout: Path = CHECKOUT, clock: Callable[[], float] = time.time) -> None:
    """Once a day, and again after an install. A failed look keeps the last answer and waits a day too, as the timer comes every few minutes."""
    last = store.read(STATE)
    try:
        head, clone = since(store, checkout), run("git", "-C", str(checkout), "rev-parse", "HEAD").strip()
        same = (head, clone) == (last.get("head"), last.get("clone", clone))
        if same and clock() - last["looked"] < EVERY:
            return
        found = last.get("missing", []) if same else []
        try:
            found = missing(checkout, head)
        finally:
            store.write(STATE, {"looked": clock(), "head": head, "clone": clone, "missing": found})
    except STOPS as failed:
        print(f"Couldn't look for a newer workshop: {failed}")


def attempt(argv: list[str], cwd: Path, timeout: float) -> str | None:
    """What a command that failed said, or None where its exit code was 0. A failure that said nothing gives its exit code."""
    try:
        done = _run_bounded(tuple(argv), cwd, None, None, timeout)
    except (OSError, subprocess.TimeoutExpired) as failed:
        return f"{argv[0]}: {failed}"
    return None if done.returncode == 0 else (done.stdout + done.stderr).strip() or f"{Path(argv[0]).name} exited {done.returncode}"


def doctor_faults(checkout: Path) -> list[str]:
    """The `FAIL` lines of the doctor of the clone, or all it said where it has none. Empty where it passed."""
    bad = attempt([str(checkout / "plugins/workshop/bin/workshop"), "doctor", "--no-launch"], checkout, DOCTOR_SECONDS)
    return [] if bad is None else [line for line in bad.splitlines() if line.startswith("FAIL")] or [bad]


def git(checkout: Path, *argv: str) -> str:
    return run("git", "-C", str(checkout), *argv).strip()


def installed_copy(checkout: Path, link: Path) -> bool:
    return link.resolve() == (checkout / "plugins/workshop/bin/workshop").resolve()


def guard_clone(checkout: Path, link: Path) -> None:
    """Refuses unless the checkout is the installed copy, on `main` with nothing of its own."""
    if not installed_copy(checkout, link):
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
    for found in store.readable():
        if found.stands == "finished":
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
    try:
        checks = tools.commit_checks(repo, sha)
    except ToolError as unread:  # even a 502 says nothing about the commit
        raise Waiting(str(unread)) from unread
    if (state := ci_state(checks)) == "passed":
        return
    if state == "none":
        raise Waiting(f"Not updating: main at {sha[:7]} has no checks yet.")
    named = [c["name"] for c in checks if c["state"] in FAILED_CHECKS] if state == "failed" else [c["name"] for c in checks if c["state"] not in (*FAILED_CHECKS, *PASSED_CHECKS)]
    raise Waiting(f"Not updating: main at {sha[:7]} has {'a red' if state == 'failed' else 'a running'} check: {', '.join(named)}.")


def go_back(checkout: Path, old: str, new: str, why: str) -> str:
    """Puts the clone back on `main` at the commit it came from, and installs that. Returns what to say, and raises where either step fails. Nothing here loads code from the new commit."""
    try:
        git(checkout, "reset", "--keep", old)
    except ToolError as stuck:
        raise ToolError(f"{why} Going back to {old[:7]} failed too: {stuck}. The clone is at {new[:7]}.") from stuck
    if (again := attempt([str(checkout / "install.sh")], checkout, INSTALL_SECONDS)) is not None:
        raise ToolError(f"{why} Going back to {old[:7]} installed nothing either: {again}. The clone is at {old[:7]}, from {new[:7]}.")
    return f"{why} Went back to {old[:7]} and installed it."


def fast_forward(checkout: Path, head: str, new: str) -> None:
    """Moves the clone from `head` to `new`. A git lock raises Waiting, with the clone as it was."""
    english = {**os.environ, "LC_ALL": "C"}  # LOCKED matches the English words
    index = git(checkout, "ls-files", "-s")
    try:
        run("git", "-C", str(checkout), "merge", "--ff-only", new, env=english)
    except ToolError as failed:
        if not LOCKED.search(str(failed)):
            raise
        why = f"Not updating: git met a lock in {checkout}. {failed}"
        if git(checkout, "ls-files", "-s") != index:  # the same index means git moved no file
            undo_merge(checkout, head, new, why, english)
        raise Waiting(why) from failed


def undo_merge(checkout: Path, head: str, new: str, why: str, env: dict[str, str]) -> None:
    """Puts the files back where git moved them but not the branch. Where `HEAD` has moved, someone else's merge landed, and its files stay."""
    for tried in range(1, UNDO_TRIES + 1):
        if git(checkout, "rev-parse", "HEAD") != head:
            return
        try:
            run("git", "-C", str(checkout), "read-tree", "-m", "-u", new, head, env=env)  # unlike a reset, this keeps a person's edits
            break
        except ToolError as stuck:
            if tried == UNDO_TRIES or not LOCKED.search(str(stuck)):
                raise ToolError(f"{why} Putting the files back failed too: {stuck}. The files are at {new[:7]} and HEAD is at {head[:7]}.") from stuck
            time.sleep(tried / 2)
    if git(checkout, "rev-parse", "HEAD") != head:
        raise ToolError(f"{why} HEAD moved while the files went back to {head[:7]}, so they may be old. Check with: git -C {checkout} status")


def installed_commit(store: Store, checkout: Path, head: str) -> str:
    """The commit last installed in full. Without a record, `head` counts only where `install.sh --check` finds nothing different."""
    if recorded := store.read(INSTALLED_STATE).get("commit", ""):
        return recorded
    return head if attempt([str(checkout / "install.sh"), "--check"], checkout, INSTALL_SECONDS) is None else ""


def update(store: Store, tools: Tools, checkout: Path = CHECKOUT, link: Path = LINK, clock: Callable[[], float] = time.time, by_tick: Callable[[], None] | None = None, tip: str = "") -> str:
    """Moves the installed clone to the tip of `main`, and installs it. Needs the lock held: no tick may start an agent meanwhile. Before the merge the record keeps the commit to go back to and the one being tried, so a cut-off install leaves both.

    `by_tick` is set for the tick's own install, which skips the fetch and lets agents work on. `update` calls it before the clone moves. `tip` holds the commit to try, as another fetch can move `origin/main`.
    """
    guard_clone(checkout, link)
    if not by_tick:
        fetch(checkout)
    head, new = git(checkout, "rev-parse", "HEAD"), tip or git(checkout, "rev-parse", ORIGIN_MAIN)
    installed = installed_commit(store, checkout, head)
    if installed == new and head == new:
        return f"Nothing to update: the installed workshop is at main, {new[:7]}."
    if not ancestor(checkout, head, new):
        if tip and ancestor(checkout, new, head) and ancestor(checkout, head, ORIGIN_MAIN):
            raise Waiting(f"{checkout} is already past {new[:7]}, so nothing was updated.")
        raise ToolError(f"{checkout} has commits of its own on main, so nothing was updated.")
    record = store.read(INSTALLED_STATE)
    cut_off = head == new or head == record.get("trying")
    old = installed if installed and cut_off and ancestor(checkout, installed, head) else head
    if not by_tick:
        guard_agents(store, tools)
    guard_checks(tools, checkout, new)
    if by_tick:
        by_tick()
    store.write(INSTALLED_STATE, {"commit": installed or head, "trying": new})
    try:
        fast_forward(checkout, head, new)
    except Waiting:
        store.write(INSTALLED_STATE, record)  # or an install cut off before this is forgotten
        raise

    def fail(why: str, error: Callable[[str], ToolError] = ToolError) -> None:
        if old == new:
            raise ToolError(f"{why} There is no older commit to go back to.")
        raise error(go_back(checkout, old, new, why))

    if (bad := attempt([str(checkout / "install.sh")], checkout, INSTALL_SECONDS)) is not None:
        fail(f"The install of {new[:7]} failed: {bad}.")
    if lines := doctor_faults(checkout):
        fail(f"The doctor failed on {new[:7]}: {'; '.join(lines)}.", partial(DoctorFailed, lines=lines))
    store.write(INSTALLED_STATE, {"commit": new})
    store.write(STATE, {"looked": clock(), "head": new, "clone": new, "missing": []})
    titles = git(checkout, "log", "--format=%s", f"{old}..{new}").splitlines()
    return f"{INSTALLED} {new[:7]}: {'; '.join(titles) or 'installed again'}."
