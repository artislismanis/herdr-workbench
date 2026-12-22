"""One full test suite at a time on the machine. See docs/reference/commands.md, "workshop suite"."""

import contextlib
import math
import os
import re
import select
import signal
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
# A deny rule matches the command's text, which starts with the wrapper here, so the wrapper refuses these itself.
REFUSED = {"git", "gh", "herdr", "workshop", "kill", "pkill", "killall", "xargs", "rm", "mv", "cp", "ln", "rsync", "install", "tee", "sed", "dd", "truncate"}
SHELLS = {"sh", "bash", "zsh", "dash"}
LAUNCHERS = {"env", "nice", "nohup", "stdbuf", "sudo", "time", "timeout", "exec", "uv", "uvx", "pipx"}  # each runs a program named after it


def line_root() -> Path:
    """Under HOME and not the state folder, so a workshop with a state of its own still waits in the same line."""
    return Path.home() / ".local" / "state" / "workshop-suite"


def refused(argv: list[str]) -> str:
    """The word that stops `argv` going through the wrapper, or an empty string. Only a word in the place of a program is read."""
    shell, python, env, launcher = "", False, False, ""
    after = False  # an option came last, so the next word may be its value
    for at, arg in enumerate(argv):
        if arg.startswith("-"):
            if shell and re.fullmatch(r"-\w*c\w*", arg):
                return f"{shell} -c"
            if env and re.match(r"-[i0v]*S|--s(p|=|$)", arg):  # holds the program inside one string
                return "env -S"
            held = "=" in arg or (launcher == "stdbuf" and re.match(r"-[ioe].", arg))  # the option holds its value
            after = not held and arg != "--" and not (python and re.fullmatch(r"-\w*m", arg))  # the program follows these two
            continue
        if "=" in arg or arg == "run" or re.match(r"\+?\.?\d|\+?(?i:inf(inity)?)[smhd]?$", arg):  # a variable, `uv run` or the time of `timeout`
            after = False
            continue
        word = arg.rsplit("/", 1)[-1].split(".")[0] if at == 0 or arg.rsplit("/", 2)[-2:-1] in ([], ["bin"]) else ""  # not plugins/workshop
        if word in REFUSED:
            return word
        if word in SHELLS:
            shell = word
        elif word.startswith("python"):
            python = True
        elif word in LAUNCHERS:
            launcher = word
            env = env or word == "env"
        elif not after:
            break  # the program, so the rest are its own arguments
        after = False
    return ""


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


def run_in(runs: list[Run], folder: str) -> Run | None:
    return next((run for run in runs if run.worktree and Path(folder).is_relative_to(Path(run.worktree).resolve())), None)


def run(argv: list[str], started: str = "", what: str = "") -> int:
    """Becomes `argv` once the line is this process's, so it returns only if `argv` can't run. `started` is a file that gets the time the line was taken."""
    idle = float(os.environ.get(IDLE) or 180)
    root = line_root()
    root.mkdir(parents=True, exist_ok=True)
    what = what or Path(argv[0]).name  # not its arguments, as one can hold a token
    turn = Turn(root, what)
    # A holder above this one already has the line, so waiting for it would never end.
    held = os.environ.get(HELD, "").rpartition(":")
    if not (held[0] == str(root) and held[2].isdigit() and holder(root).get("pid") == int(held[2])):
        # saving, as a suite runs whatever workshop's own code has become while it waited.
        turn.take(math.inf, lambda said: print(f"Waiting in line to run a full test suite. {said}", file=sys.stderr, flush=True), saving=True)
        os.environ[HELD] = f"{root}:{os.getpid()}"
        _keep(turn.lock.fileno(), what, idle)
    if started:
        # Whole or not at all, as a part of the number would read as a time long past.
        Path(f"{started}.new").write_text(str(time.time()), encoding="utf-8")
        os.replace(f"{started}.new", started)
    # An exec keeps the ignored signals, and Python ignores these two itself.
    for number in (signal.SIGPIPE, signal.SIGXFSZ):
        signal.signal(number, signal.SIG_DFL)
    try:
        os.execvp(argv[0], argv)
    except OSError as failed:
        print(f"workshop suite: can't run {argv[0]}: {failed}", file=sys.stderr)
        return 127


def _keep(lock: int, name: str, idle: float) -> None:
    """Leaves a process holding the lock until this one ends or is stopped for no progress. The suite can then be this very process, and nothing it leaves behind holds the line."""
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
    _watch(top, suite, name, idle, others, taken)


def _watch(top: int, suite: int, name: str, idle: float, others: Set[int], taken: float) -> None:
    """Never returns. An `idle` of 0 only waits for the suite to end."""
    try:
        if idle > 0 and _hung(top, suite, idle, others):
            _stop(top, name, idle, int(time.monotonic() - taken), others)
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


def _hung(top: int, suite: int, idle: float, others: Set[int]) -> bool:
    """Waits until the suite ends, or until its whole tree has written nothing and used under 1% of a core for `idle` seconds."""
    since, before = time.monotonic(), (0.0, -1)
    while not select.select([suite], [], [], min(5, idle / 10))[0]:
        tree = _tree(top, others)
        used = sum(tree.values()), sum(map(_written, tree))
        if used[1] != before[1] or abs(used[0] - before[0]) >= idle / 100:
            since, before = time.monotonic(), used
        elif time.monotonic() - since >= idle:
            return True
    return False


def _stop(top: int, name: str, idle: float, held: int, others: Set[int]) -> None:
    """Stops the suite and what it started, each by a handle on the process, so a reused pid is never hit. Not its group, which can be the caller's."""
    handles = {}
    for pid in _tree(top, others):
        with contextlib.suppress(ProcessLookupError):
            handles[pid] = os.pidfd_open(pid)
    tree = _tree(top, others)
    handles = {pid: handle for pid, handle in handles.items() if pid in tree}
    folder = os.readlink(f"/proc/{top}/cwd")
    with contextlib.suppress(OSError):  # the event says it too, where the output is closed or full
        said = os.open(f"/proc/{top}/fd/2", os.O_WRONLY | os.O_APPEND | os.O_NONBLOCK)
        os.write(said, f"\nworkshop suite: stopped {name}, as it made no progress for {idle:g} seconds. It had the line for {held} seconds. Exit code {HUNG}.\n".encode())
        os.close(said)
    # The top first, by a signal no program uses, so the caller gets this exit code and not one the program picks as its children die.
    for pid, handle in handles.items():
        _signal(handle, signal.SIGRTMAX if pid == top else signal.SIGTERM)
        _signal(handle, signal.SIGCONT)  # a suspended one gets the signal only once it goes on
    left, deadline = set(handles.values()), time.monotonic() + min(KILL_GRACE, idle)
    while left and (wait := deadline - time.monotonic()) > 0:
        left -= set(select.select(list(left), [], [], wait)[0])
    for handle in left:
        _signal(handle, signal.SIGKILL)
    store = Store(state_root())
    run = run_in(store.all(), folder)
    store.note(run.repo if run else "workshop", run.key if run else "suite", "suite_hung", command=name, held=held)


def _signal(handle: int, number: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):  # it ended, or runs as another user
        signal.pidfd_send_signal(handle, number)


def cli(args: list[str]) -> int:
    argv = args[1:] if args[:1] == ["--"] else args
    if not argv:
        print("Usage: workshop suite -- <command> [arg...]", file=sys.stderr)
        return 2
    if word := refused(argv):
        print(f"workshop suite: it runs a test suite, not `{word}`. If that word belongs to your test run, put `--` before the test program. If not, run that command on its own.", file=sys.stderr)
        return 2
    return run(argv)


def hold(args: list[str]) -> int:
    """For workshop's own qa command, which is the person's and so is not screened."""
    # The outer shell takes the exit code of a hung qa, so the person's own shell still runs its cleanup trap. Its own trap makes it wait for that.
    return run(["sh", "-c", 'trap : TERM; "$@"; exit $?', "sh", *args[1:]], started=args[0], what="qa")
