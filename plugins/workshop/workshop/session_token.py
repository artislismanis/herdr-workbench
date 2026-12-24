"""The SessionStart hook that has the `gh` and `git` of an agent use the token of its own kind."""

import json
import os
import re
import shlex
import sys
from collections.abc import Callable, Iterable
from pathlib import Path

from . import gh_login, spacing
from .livecheck import OUTER_STATE
from .pipeline import ID
from .tools import LOCAL_SETTINGS, refuses_acting

SETTINGS_LEAD = 5  # seconds. An older version wrote the record well within this of the settings


def session_token(root: Path, build: str, read: str, stdin: str, environ: dict[str, str]) -> None:
    """Sends the `gh` and `git` of a session's shell to the stand-in, which finds the token of its kind at each call. A resume has no flags and can lack those settings, so a recorded agent gets them here, with its key gone or the config broken too. Its calls then fail and never use your login. NEW_SESSION in the settings is what a session with no record is recorded as: "lead", "read-build", or "read" where they give no other. Any other session, such as yours, is left as it is. With a read-only key set, an older version recorded every builder as "build", one on your login too. The argument `build` is `agent_token_file` in the config. Where it is empty, such a session keeps what its settings give it only if it began on your login. `read` decides nothing."""
    given = json.loads(stdin or "{}")
    session = str(given.get("session_id", ""))
    if not re.fullmatch(ID, session):
        return
    if gh_login.ours(environ):
        kind = environ.get(gh_login.NEW_SESSION)
        gh_login.record_new(session, kind if kind in ("lead", "read-build") else "read")
    record = root / "agent-settings" / "sessions" / session
    if not (target := environ.get("CLAUDE_ENV_FILE")):
        return
    if gh_login.ours(environ) or not keeps_its_settings(record, build):
        append(target, gh_login.shell_lines(gh_login.BIN, True))  # docs/reference/safety.md: before the read below, which a broken file can stop
    if (extra := record.with_name(f"{session}.env")).is_file():
        append(target, f"export {' '.join(f'{key}={shlex.quote(value)}' for key, value in json.loads(extra.read_text(encoding='utf-8')).items())}\n")


def append(target: str, lines: str) -> None:
    with open(target, "a", encoding="utf-8") as out:
        out.write(lines)


def keeps_its_settings(record: Path, build: str) -> bool:
    """Whether this session is left with what its settings give it. That takes no record at all, as for yours, or one that says so in full. An empty, odd or unreadable record is one of an agent, so its calls never use your login."""
    try:
        kind = record.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    return kind in ("login", "lead") or (kind == "build" and not build and began_on_your_login(record))


def began_on_your_login(record: Path) -> bool:
    """Whether the builder with this "build" record started on your login. An older version wrote the settings of an agent just before its record, with any token in them. Where those settings are gone or can't be read, the answer is no, so its calls never use your login. The settings of a single call never held its token, so they show nothing."""
    try:
        written = record.stat().st_mtime
        near = {at: settings for settings in record.parents[1].glob("*.json") if not settings.name.startswith("one-off-") and 0 <= written - (at := settings.stat().st_mtime) <= SETTINGS_LEAD}
        return bool(near) and {*gh_login.TOKEN_KEYS}.isdisjoint({**json.loads(near[max(near)].read_text(encoding="utf-8")).get("env", {})})
    except (OSError, ValueError, AttributeError, TypeError, RecursionError):
        return False


def acting_guard(root: Path, stdin: str, environ: dict[str, str]) -> str:
    """The PreToolUse hook. A resumed run agent has lost its launch flags, and with them the acting rules. A session the record marks as a run agent is refused the acting commands its step's grant leaves. A talk, or a session with no record, passes. Returns the refusal, or nothing."""
    event = json.loads(stdin or "{}")
    session = str(event.get("session_id", ""))
    command = (event.get("tool_input") or {}).get("command", "")
    if event.get("tool_name") != "Bash" or not isinstance(command, str) or not re.fullmatch(ID, session):
        return ""
    return held(session, [Path(environ.get(OUTER_STATE) or root)], [str(event.get("cwd") or "/")], lambda grant: refuses_acting(command, grant))


def held(session: str, states: list[Path], cwds: list[str], refuses: Callable[[Iterable[str]], bool], in_run: Callable[[str], bool] = lambda cwd: True) -> str:
    """Why this session can't do the act in hand, or nothing. `refuses` says whether the act is refused to a run agent with a given grant. `states` are the state folders to read records in, where records are written first. `in_run` narrows which folders under ~/.herdr/worktrees are run worktrees."""
    records = []
    for root in states:
        try:
            records.append(json.loads((root / "agent-settings" / "sessions" / f"{session}.guard").read_text(encoding="utf-8")))
        except FileNotFoundError:
            continue
        except OSError:  # a record that can't be read is not a record that isn't there
            return "Refused: the record of run agents can't be read, so this session can't be told from a run agent." if refuses(()) else ""
    if not records:
        folder = states[0] / "agent-settings" / "sessions"
        if folder.is_dir() and not os.access(folder, os.W_OK | os.X_OK) and refuses(()):
            return "Refused: the record of run agents can't be written, so this session can't be told from a run agent."
        worktrees = (Path.home() / ".herdr" / "worktrees").resolve()  # a run agent can move its record, so a session with none in a run worktree is read as one
        if any(Path(cwd).resolve().is_relative_to(worktrees) and in_run(cwd) for cwd in cwds) and refuses(()):
            return "Refused: no record says this session is yours, and it sits in a run worktree, so it is read as a run agent."
        return ""
    if any(record.get("role") == "run" and refuses(record.get("grant") or ()) for record in records):
        return "Refused: a run agent doesn't run workshop commands that act for the person, or herdr commands that type into a pane."
    return ""


def guard_main(root: Path) -> int:
    """The hook in the local settings. It judges spacing by the deny rules there, which are all that a resume has."""
    def judge(stdin: str) -> str:
        if refused := acting_guard(root, stdin, dict(os.environ)):
            return refused
        local = Path(os.environ.get("CLAUDE_PROJECT_DIR") or json.loads(stdin or "{}").get("cwd") or "/") / LOCAL_SETTINGS
        return spacing.refusal(stdin, local) if local.exists() else ""

    return spacing.answer(judge)


def main(root: Path, build: str, read: str) -> int:
    try:
        session_token(root, build, read, sys.stdin.read(), dict(os.environ))
    except (OSError, ValueError, AttributeError, TypeError, RecursionError) as failed:
        print(f"workshop session-token: {failed}", file=sys.stderr)
    return 0  # a hook that fails leaves the made-up token of the settings, which gets no answer from GitHub
