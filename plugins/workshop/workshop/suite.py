"""One full test suite at a time on the machine. See docs/reference/commands.md, "workshop suite"."""

import contextlib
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


def run(argv: list[str], started: str = "") -> int:
    """Becomes `argv` once the line is this process's, so it returns only if `argv` can't run. `started` is a file that gets the time the line was taken."""
    root = line_root()
    root.mkdir(parents=True, exist_ok=True)
    turn = Turn(root, " ".join(argv)[:80])
    # A holder above this one already has the line, so waiting for it would never end.
    held = os.environ.get(HELD, "").rpartition(":")
    if not (held[0] == str(root) and held[2].isdigit() and holder(root).get("pid") == int(held[2])):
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


def _keep(lock: int) -> None:
    """Leaves a process holding the lock until this one ends. The suite can then be this very process, and nothing it leaves behind holds the line."""
    suite = os.pidfd_open(os.getpid())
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
    select.select([suite], [], [])
    os._exit(0)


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
    return run(args[1:], started=args[0])
