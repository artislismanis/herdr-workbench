"""Minutes on test calls, by step: test_minutes.md."""

import re
import shlex
from collections import defaultdict
from collections.abc import Callable, Iterator
from pathlib import PurePosixPath
from typing import Any

from ..events import ID, NUMBER, Event, Field

RUNNERS = {"pytest", "bats", "unittest", "npm test"}
TEST_FILE = re.compile(r"test_.*\.py|.*_test\.py")
# Programs that run another one, named later in the same command.
LAUNCHERS = {"env", "exec", "nice", "nohup", "npx", "pipx", "poetry", "stdbuf", "sudo", "timeout", "uv", "uvx", "workshop", "xargs"}
TAKES_VALUE = {"--with", "--from", "--project", "--directory", "--extra", "--group", "-u", "-s"}
SUBCOMMANDS = {"bun", "cargo", "dotnet", "go", "gradle", "gradlew", "make", "mvn", "npm", "pnpm", "yarn"}
KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "time"}
SEPARATORS = ";&|()\n"
HUGE = 64 * 1024  # a longer command counts as no test run: test_minutes.md
# An escape or a quoted string, kept as written, or else a comment: a `#` that starts a word.
COMMENT = re.compile(r""" \\. | '[^']*' | "(?:\\.|[^"\\])*" | (?<![^\s;&|()])\#[^\n]* """, re.DOTALL | re.VERBOSE)


def picker(commands: dict[str, Any]) -> Callable[[str], bool]:
    """Whether a shell command runs tests. The repo's own commands add their runners."""
    runners = set(RUNNERS)
    for command in (commands.get("touched") or {}).values():
        runners |= _named(command, lambda words, program: "{files}" in " ".join(words))
    runners |= _named(commands.get("test"), lambda words, program: "$TEST" in " ".join(words))
    runners |= _named(commands.get("qa"), lambda words, program: "test" in program)  # qa runs lint too
    runners -= {"", "bash", "sh", "zsh"}  # a shell would make each script a test
    return lambda command: any((program := _program(words)) in runners or TEST_FILE.fullmatch(program) for words in _calls(command))


def _named(command: str | list[str] | None, counts: Callable[[list[str], str], bool]) -> set[str]:
    parts = [command] if isinstance(command, str) else command or []
    return {program for part in parts for words in _calls(part) if counts(words, program := _program(words))}


def _calls(command: str) -> Iterator[list[str]]:
    """The words of each simple command in a shell line. Text in quotes or a heredoc starts none."""
    from ..engine_base import unbodied  # here, as `workshop update` loads no feature file

    if len(command) > HUGE:  # the reads below would hold up the tick
        return
    text = unbodied(command.replace("\\\n", " "))
    text = COMMENT.sub(lambda found: "" if found[0].startswith("#") else found[0], text)
    lexer = shlex.shlex(text, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    try:
        tokens = list(lexer)
    except ValueError:  # an unclosed quote: the shell wouldn't run it either
        return
    words: list[str] = []
    for token in [*tokens, "\n"]:
        if token.strip(SEPARATORS):
            words.append(token)
        elif words:
            yield words
            words = []


def _program(words: list[str]) -> str:
    """What a simple command runs: `pytest`, a module after `python -m`, a script of Python, or a program with its subcommand."""
    launched, value = False, False
    for at, word in enumerate(words):
        name = word.rsplit("/", 1)[-1].split("@")[0]
        if value or word in KEYWORDS or re.match(r"\w+=", word):
            value = False
        elif name in LAUNCHERS:
            launched = True
        elif launched and (word.startswith("-") or word in ("run", "suite", "tool") or word[:1].isdigit()):
            value = word in TAKES_VALUE
        elif name.startswith("python"):
            rest = words[at + 1 :]
            if "-m" in rest[:-1]:
                return rest[rest.index("-m") + 1]
            return "" if "-c" in rest else next((PurePosixPath(arg).name for arg in rest if arg.endswith(".py")), "")
        elif name in SUBCOMMANDS:
            return f"{name} {next((arg for arg in words[at + 1 :] if not arg.startswith('-') and arg != 'run'), '')}"
        else:
            return "" if word in ("test", "[") else name  # the shell's own, not a script at a path
    return ""


def record(engine: Any, run: Any, step: str, spans: list[tuple[float, float]]) -> None:
    """Logs a round's test time. Calls that overlap count the shared time once."""
    seconds, reached = 0.0, 0.0
    for start, end in sorted(spans):
        seconds += max(0.0, end - max(start, reached))
        reached = max(reached, end)
    if minutes := round(seconds / 60, 2):
        engine.store.event(run, "tested", step=step, minutes=minutes, calls=len(spans))


def figures(events: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    found: dict[str, dict[str, float]] = defaultdict(lambda: {"minutes": 0.0, "calls": 0})
    for e in events:
        if e["type"] == "tested":
            found[e["step"]]["minutes"] += e["minutes"]
            found[e["step"]]["calls"] += e["calls"]
    return {step: {"minutes": round(n["minutes"], 2), "calls": n["calls"]} for step, n in sorted(found.items())}


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"test_minutes_by_step": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = [f"  {step}: {n['minutes']:.1f} min, {n['calls']} calls" for step, n in figures(events).items()]
    return ["Test time by step:", *found] if found else []


EVENTS = {
    "tested": Event(
        "2026-12-23",
        "A round of a step spent time on test calls. Nothing of any command is recorded.",
        {
            "step": Field("the step that ran the tests", mark=ID),
            "minutes": Field("the minutes the calls ran, overlaps counted once", mark=NUMBER),
            "calls": Field("how many calls, `1` for the run of `qa`", mark=NUMBER),
        },
    )
}
