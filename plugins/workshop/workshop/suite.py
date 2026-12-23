"""One full test suite at a time on the machine. See docs/reference/commands.md, "workshop suite"."""

import contextlib
import fcntl
import math
import os
import re
import select
import signal
import stat
import sys
import time
from collections.abc import Set
from pathlib import Path
from typing import Any

from .launch import Turn, holder
from .pipeline import state_root
from .store import Run, Store
from .tools import HUNG, KILL_GRACE

HELD = "WORKSHOP_SUITE_HELD"  # set for what runs inside the line, as <folder>:<pid of the holder>
IDLE = "WORKSHOP_SUITE_IDLE"  # seconds without progress before a suite is stopped, 180 where it isn't set
LIMIT = "WORKSHOP_SUITE_LIMIT"  # seconds a suite has the line at most, 2700 where it isn't set
STARTS = ("pytest", "bats", "npm test", "npm run", "npx", "uv run", "uvx", "poetry run", "python -m pytest", "python -m unittest", "./lint.sh")
WAITS = "waits"  # a note for each wait in line, named by its start, holding its folder and last touched as it ended
WAITS_KEPT = 30 * 24 * 60 * 60  # seconds, far past any step


def line_root() -> Path:
    """Under HOME and not the state folder, so a workshop with a state of its own still waits in the same line."""
    return Path.home() / ".local" / "state" / "workshop-suite"


def accepted(argv: list[str]) -> bool:
    """Whether `argv` starts like a test suite. Nothing after the start is read: docs/reference/commands.md."""
    if argv[0] in ("bash", "sh"):  # +c runs a string as -c does, and a bare name is looked up on PATH
        script = "".join(argv[1:2])
        return script[:1] not in ("", "-", "+") and ("/" in script or "." in script)
    named = ["python" if re.fullmatch(r"python(\d+(\.\d+)*)?", Path(argv[0]).name) else argv[0], *argv[1:]]
    return any(named[: len(start)] == start for start in map(str.split, STARTS))


def program(what: str) -> str:
    """The name alone, as an argument can hold a token."""
    return Path(what.split()[0]).name


def holding() -> dict[str, Any]:
    """What has the line, since when and in which folder. Empty where nothing has it."""
    held = holder(line_root())
    try:
        return {"command": program(held["what"]), "since": held["since"], "folder": os.readlink(f"/proc/{held['pid']}/cwd")} if held else {}
    except (FileNotFoundError, ProcessLookupError, PermissionError):  # it ended, or the pid is another user's by now
        return {}


def _inside(folder: str, worktree: str | Path) -> bool:
    return Path(folder).is_relative_to(Path(worktree).resolve())


def run_in(runs: list[Run], folder: str) -> Run | None:
    return next((run for run in runs if run.worktree and _inside(folder, run.worktree)), None)


def _mark_wait(note: Path, folder: str) -> None:
    """Called at each look, so the wait of a killed process counts up to its end."""
    try:
        os.utime(note)
    except FileNotFoundError:
        note.parent.mkdir(exist_ok=True)
        for old in note.parent.iterdir():
            with contextlib.suppress(OSError):  # another one cleared it, or it is no note
                if time.time() - old.stat().st_mtime > WAITS_KEPT:
                    old.unlink()
        note.write_text(folder, encoding="utf-8")


def waits(worktree: Path, since: float) -> list[tuple[float, float]]:
    """The start and end of each wait in line from this worktree that ended after `since`."""
    found = []
    for note in (line_root() / WAITS).glob("*-*"):
        with contextlib.suppress(OSError, ValueError):  # cleared meanwhile, or no note of ours, which must not stop every step
            if (until := note.stat().st_mtime) > since and _inside(note.read_text(encoding="utf-8"), worktree):
                found.append((float(note.name.partition("-")[0]), until))
    return found


def in_line(spans: list[tuple[float, float]], since: float, until: float) -> float:
    """The seconds between `since` and `until` that the waits take up, once where they overlap."""
    total = 0.0
    for start, end in sorted(spans):
        start, end = max(start, since), min(end, until)
        if end > start:
            total, since = total + end - start, end
    return total


def run(argv: list[str], started: str = "", what: str = "", limit: float = 0) -> int:
    """Becomes `argv` once the line is this process's, so it returns only if `argv` can't run. `started` is a file that gets the time the line was taken. A `limit` of 0 is none."""
    idle = float(os.environ.get(IDLE) or 180)
    root = line_root()
    root.mkdir(parents=True, exist_ok=True)
    what = what or Path(argv[0]).name  # not its arguments, as one can hold a token
    turn = Turn(root, what)
    # A holder above this one already has the line, so waiting for it would never end.
    held = os.environ.get(HELD, "").rpartition(":")
    if not (held[0] == str(root) and held[2].isdigit() and holder(root).get("pid") == int(held[2])):
        # saving, as a suite runs whatever workshop's own code has become while it waited.
        note, folder = root / WAITS / f"{time.time()}-{os.getpid()}", os.getcwd()
        turn.take(math.inf, lambda said: print(f"Waiting in line to run a full test suite. {said}", file=sys.stderr, flush=True), saving=True, waiting=lambda: _mark_wait(note, folder))
        os.environ[HELD] = f"{root}:{os.getpid()}"
        _keep(turn.lock.fileno(), what, idle, limit)
    if started:
        # Whole or not at all, as a part of the number would read as a time long past.
        Path(f"{started}.new").write_text(str(time.time()), encoding="utf-8")
        os.replace(f"{started}.new", started)
    for stream in (1, 2):  # else what the suite writes as it is stopped lands on top of the reason
        with contextlib.suppress(OSError):  # the caller closed it
            if stat.S_ISREG(os.fstat(stream).st_mode):
                fcntl.fcntl(stream, fcntl.F_SETFL, fcntl.fcntl(stream, fcntl.F_GETFL) | os.O_APPEND)
    # An exec keeps the ignored signals, and Python ignores these two itself.
    for number in (signal.SIGPIPE, signal.SIGXFSZ):
        signal.signal(number, signal.SIG_DFL)
    try:
        os.execvp(argv[0], argv)
    except OSError as failed:
        print(f"workshop suite: can't run {argv[0]}: {failed}", file=sys.stderr)
        return 127


def _keep(lock: int, name: str, idle: float, limit: float) -> None:
    """Leaves a process holding the lock until this one ends or is stopped. The suite can then be this very process, and nothing it leaves behind holds the line."""
    top, taken = os.getpid(), time.monotonic()
    suite = os.pidfd_open(top)
    others = _tree(top).keys() - {top}  # a job of the shell that became this process is no part of the suite
    if middle := os.fork():
        os.close(suite)
        # A caller that ignores SIGCHLD leaves no child to wait for.
        with contextlib.suppress(ChildProcessError):
            os.waitpid(middle, 0)
        return
    # Forked twice, so the suite gets no child it never started. Its own session, so no signal to the suite's group frees the line early.
    os.setsid()
    if os.fork():
        os._exit(0)
    null = os.open(os.devnull, os.O_RDWR)
    for stream in (0, 1, 2):
        os.dup2(null, stream)
    # The caller's pipes must close when the suite ends, so nothing else stays open here.
    low, high = sorted((lock, suite))
    os.closerange(3, low)
    os.closerange(low + 1, high)
    os.closerange(high + 1, os.sysconf("SC_OPEN_MAX"))
    _watch(top, suite, name, idle, limit, others, taken)


def _watch(top: int, suite: int, name: str, idle: float, limit: float, others: Set[int], taken: float) -> None:
    """Never returns. With both an `idle` and a `limit` of 0 it only waits for the suite to end."""
    try:
        if (idle > 0 or limit > 0) and (why := _hung(top, suite, idle, limit, others, taken)):
            said = {"idle": f"it made no progress for {idle:g} seconds", "limit": f"it ran past the total limit of {limit:g} seconds"}[why]
            _stop(top, name, why, said, min(KILL_GRACE, idle) if idle > 0 else KILL_GRACE, int(time.monotonic() - taken), others)
    finally:  # a fault in the watch must neither free the line early nor go on to run the suite again
        select.select([suite], [], [])
        os._exit(0)


def _tree(top: int, others: Set[int] = frozenset()) -> dict[int, float]:
    """The CPU seconds of `top` and of each process under it, with those of the children each has seen end. Leaves out `others` and what they start."""
    found: dict[int, tuple[int, float]] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        with contextlib.suppress(FileNotFoundError, ProcessLookupError):
            fields = stat.read_bytes().rpartition(b")")[2].split()
            found[int(stat.parent.name)] = int(fields[1]), sum(map(int, fields[11:15])) / os.sysconf("SC_CLK_TCK")
    tree = [top] if top in found else []
    for pid in tree:  # grows as it goes
        tree += [child for child, (parent, _) in found.items() if parent == pid and child not in others]
    return {pid: found[pid][1] for pid in tree}


def _written(pid: int) -> int:
    """Every byte the process wrote, wherever its output goes."""
    try:
        return int(Path(f"/proc/{pid}/io").read_text(encoding="utf-8").split()[3])
    except (FileNotFoundError, ProcessLookupError, PermissionError):  # it ended, or runs as another user
        return 0


def _hung(top: int, suite: int, idle: float, limit: float, others: Set[int], taken: float) -> str:
    """Waits until the suite ends, which gives an empty string. `limit` says it had the line for that many seconds since `taken`, and `idle` that its whole tree wrote nothing and used under 1% of a core for `idle` seconds."""
    since, before = time.monotonic(), (0.0, -1)
    pause = min(5, *(seconds / 10 for seconds in (idle, limit) if seconds > 0))
    while not select.select([suite], [], [], pause)[0]:
        if 0 < limit <= time.monotonic() - taken:
            return "limit"
        if idle <= 0:
            continue
        tree = _tree(top, others)
        used = sum(tree.values()), sum(map(_written, tree))
        if used[1] != before[1] or abs(used[0] - before[0]) >= idle / 100:
            since, before = time.monotonic(), used
        elif time.monotonic() - since >= idle:
            return "idle"
    return ""


def _stop(top: int, name: str, why: str, reason: str, grace: float, held: int, others: Set[int]) -> None:
    """Stops the suite and what it started, each by a handle on the process, so a reused pid is never hit. Not its group, which can be the caller's."""
    handles: dict[int, int] = {}
    until = time.monotonic() + grace
    try:
        # Suspended as they are found, so none starts another unseen. A look that finds no new one ends it.
        while time.monotonic() < until:
            new = {}
            for pid in _tree(top, others):
                if pid not in handles:
                    with contextlib.suppress(ProcessLookupError):
                        new[pid] = os.pidfd_open(pid)
            tree = _tree(top, others)
            new = {pid: handle for pid, handle in new.items() if pid in tree}
            if not new:
                break
            handles |= new
            for handle in new.values():
                _signal(handle, signal.SIGSTOP)
        folder = os.readlink(f"/proc/{top}/cwd")
        with contextlib.suppress(OSError):  # the event says it too, where the output is closed or full
            said = os.open(f"/proc/{top}/fd/2", os.O_WRONLY | os.O_APPEND | os.O_NONBLOCK)
            os.write(said, f"\nworkshop suite: stopped {name}, as {reason}. It had the line for {held} seconds. Exit code {HUNG}.\n".encode())
            os.close(said)
    finally:  # a fault above must not leave the suite suspended, as it would hold the line for good
        # The top gets a signal no program uses, so the caller gets this exit code and not one the program picks as its children die. It goes on last: a parent that ends before its suspended child can get that child a SIGHUP.
        for pid, handle in reversed(handles.items()):
            _signal(handle, signal.SIGRTMAX if pid == top else signal.SIGTERM)
            _signal(handle, signal.SIGCONT)
    left, deadline = set(handles.values()), time.monotonic() + grace
    while left and (wait := deadline - time.monotonic()) > 0:
        left -= set(select.select(list(left), [], [], wait)[0])
    for handle in left:
        _signal(handle, signal.SIGKILL)
    store = Store(state_root())
    run = run_in(store.all(), folder)
    store.note(run.repo if run else "workshop", run.key if run else "suite", "suite_hung", command=name, held=held, why=why)


def _signal(handle: int, number: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):  # it ended, or runs as another user
        signal.pidfd_send_signal(handle, number)


def cli(args: list[str]) -> int:
    argv = args[1:] if args[:1] == ["--"] else args
    if not argv:
        print("Usage: workshop suite -- <command> [arg...]", file=sys.stderr)
        return 2
    if not accepted(argv):
        starts = ", ".join(f"`{start}`" for start in STARTS)
        print(f"workshop suite: it runs a command that starts with {starts}, or `bash` or `sh` with the path of a script. Put any other test suite in a script and run that with `bash`.", file=sys.stderr)
        return 2
    return run(argv, limit=float(os.environ.get(LIMIT) or 2700))


def hold(args: list[str]) -> int:
    """For workshop's own qa command, which is the person's and so is not screened."""
    # The outer shell takes the exit code of a hung qa, so the person's own shell still runs its cleanup trap. Its own trap makes it wait for that.
    return run(["sh", "-c", 'trap : TERM; "$@"; exit $?', "sh", *args[1:]], started=args[0], what="qa")
