"""One full test suite at a time on the machine. See docs/reference/commands.md, "workshop suite"."""

import math
import os
import re
import select
import signal
import sys
import time
from pathlib import Path

from .launch import Turn, holder

HELD = "WORKSHOP_SUITE_HELD"  # set for what runs inside the line, as <folder>:<pid of the holder>
# A deny rule matches the command's text, which starts with the wrapper here, so the wrapper refuses these itself.
REFUSED = {"git", "gh", "herdr", "workshop", "kill", "pkill", "killall", "xargs", "rm", "mv", "tee", "sed", "dd", "truncate"}
FIRST = {"cp", "ln", "rsync", "install"}  # refused only as the command itself, as `npm install` runs no such program
SHELLS = {"sh", "bash", "zsh", "dash"}


def line_root() -> Path:
    """Under HOME and not the state folder, so a workshop with a state of its own still waits in the same line."""
    return Path.home() / ".local" / "state" / "workshop-suite"


def _unfiltered(argv: list[str]) -> list[str]:
    """`argv` with each test filter blanked, as it names tests and never a command."""
    kept, flags = list(argv), ()
    for at, arg in enumerate(argv):
        name = arg.rsplit("/", 1)[-1]
        flag, equals, _ = arg.partition("=")
        if name.startswith(("pytest", "py.test")):
            flags = ("-k", "-m")
        elif name in ("npm", "npx", "pnpm", "yarn", "jest", "vitest", "mocha", "playwright"):
            flags = ("--grep",)
        elif equals and flag in flags:
            kept[at] = ""
        # A module name has no space, so `python -m pkill` is still read.
        elif at and argv[at - 1] in flags and (argv[at - 1] != "-m" or " " in arg):
            kept[at] = ""
    return kept


def refused(argv: list[str]) -> str:
    """The word that stops `argv` going through the wrapper, or an empty string."""
    paths = [word for arg in _unfiltered(argv) for word in re.split(r"[\s;&|()'\"`$<>=]+", arg)]
    # A folder can share a command's name, such as plugins/workshop, so a path counts only where it starts `argv` or sits in a bin folder.
    words = [path.rsplit("/", 1)[-1].split(".")[0] if at == 0 or path.rsplit("/", 2)[-2:-1] in ([], ["bin"]) else "" for at, path in enumerate(paths)]
    for at, word in enumerate(words):
        if word in REFUSED or at == 0 and word in FIRST:
            return word
        if word in SHELLS and any(re.fullmatch(r"-\w*c\w*", flag) for flag in words[at + 1:]):
            return f"{word} -c"
    return ""


def run(argv: list[str], started: str = "") -> int:
    """Becomes `argv` once the line is this process's, so it returns only if `argv` can't run. `started` is a file that gets the time the line was taken."""
    root = line_root()
    root.mkdir(parents=True, exist_ok=True)
    turn = Turn(root, " ".join(argv)[:80])
    # A holder above this one already has the line, so waiting for it would never end.
    held = os.environ.get(HELD, "").rpartition(":")
    if not (held[0] == str(root) and held[2].isdigit() and _holds(root, int(held[2]))):
        # saving, as a suite runs whatever workshop's own code has become while it waited.
        turn.take(math.inf, lambda said: print(f"Waiting in line to run a full test suite. {said}", file=sys.stderr, flush=True), saving=True)
        os.environ[HELD] = f"{root}:{os.getpid()}"
        _keep(turn.lock.fileno())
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


def _holds(root: Path, pid: int) -> bool:
    return holder(root).get("pid") == pid


def _keep(lock: int) -> None:
    """Leaves a process holding the lock until this one ends. The suite can then be this very process, and nothing it leaves behind holds the line."""
    suite = os.pidfd_open(os.getpid())
    if middle := os.fork():
        os.close(suite)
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
    select.select([suite], [], [])
    os._exit(0)


def cli(args: list[str]) -> int:
    argv = args[1:] if args[:1] == ["--"] else args
    if not argv:
        print("Usage: workshop suite -- <command> [arg...]", file=sys.stderr)
        return 2
    if word := refused(argv):
        print(f"workshop suite: it runs a test suite, not `{word}`. Run that command on its own.", file=sys.stderr)
        return 2
    return run(argv)


def hold(args: list[str]) -> int:
    """For workshop's own qa command, which is the person's and so is not screened."""
    return run(args[1:], started=args[0])
