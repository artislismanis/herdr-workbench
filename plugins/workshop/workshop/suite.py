"""One full test suite at a time on the machine. See docs/reference/commands.md, "workshop suite"."""

import math
import os
import re
import signal
import subprocess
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


def refused(argv: list[str]) -> str:
    """The word that stops `argv` going through the wrapper, or an empty string."""
    paths = [word for arg in argv for word in re.split(r"[\s;&|()'\"`$<>=]+", arg)]
    # A folder can share a command's name, such as plugins/workshop, so a path counts only where it starts `argv` or sits in a bin folder.
    words = [path.rsplit("/", 1)[-1].split(".")[0] if at == 0 or path.rsplit("/", 2)[-2:-1] in ([], ["bin"]) else "" for at, path in enumerate(paths)]
    for at, word in enumerate(words):
        if word in REFUSED or at == 0 and word in FIRST:
            return word
        if word in SHELLS and any(re.fullmatch(r"-\w*c\w*", flag) for flag in words[at + 1:]):
            return f"{word} -c"
    return ""


def run(argv: list[str], started: str = "") -> int:
    """Runs `argv` once the line is this process's, and gives its exit code. `started` is a file that gets the time the line was taken."""
    root = line_root()
    root.mkdir(parents=True, exist_ok=True)
    turn = Turn(root, " ".join(argv)[:80])
    # A holder above this one already has the line, so waiting for it would never end.
    held = os.environ.get(HELD, "").rpartition(":")
    if not (held[0] == str(root) and held[2].isdigit() and _holds(root, int(held[2]))):
        # saving, as a suite runs whatever workshop's own code has become while it waited.
        turn.take(math.inf, lambda said: print(f"Waiting in line to run a full test suite. {said}", file=sys.stderr, flush=True), saving=True)
        os.environ[HELD] = f"{root}:{os.getpid()}"
    try:
        if started:
            Path(started).write_text(str(time.time()), encoding="utf-8")
        return _child(argv)
    finally:
        turn.release()


def _holds(root: Path, pid: int) -> bool:
    return holder(root).get("pid") == pid


def _child(argv: list[str]) -> int:
    """A child rather than an exec, so the lock's file stays here and nothing the suite leaves behind holds the line."""
    child: subprocess.Popen[bytes] | None = None
    early: list[int] = []

    def forward(number: int, frame: object) -> None:
        if child:
            child.send_signal(number)
        else:
            early.append(number)

    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, forward)
    try:
        child = subprocess.Popen(argv)
    except OSError as failed:
        print(f"workshop suite: can't run {argv[0]}: {failed}", file=sys.stderr)
        return 127
    for number in early:
        child.send_signal(number)
    code = child.wait()
    return 128 - code if code < 0 else code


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
