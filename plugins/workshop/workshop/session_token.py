"""The SessionStart hook that gives a resumed agent the token of its own kind."""

import json
import os
import re
import shlex
import sys
from collections.abc import Callable, Iterable
from pathlib import Path

from . import spacing
from .livecheck import OUTER_STATE
from .pipeline import ID
from .tools import LOCAL_SETTINGS, TOKEN_KEYS, refuses_acting


def session_token(root: Path, build: str, read: str, stdin: str, environ: dict[str, str]) -> None:
    """Workshop records the kind of each agent it starts by session id. A resume has no flags, so the hook finds the record and gives the token of that kind. A session with no record, such as yours, is left as it is, and the environment is never asked."""
    given = json.loads(stdin or "{}")
    session = str(given.get("session_id", ""))
    if not re.fullmatch(ID, session):
        return
    record = root / "agent-settings" / "sessions" / session
    if not (target := environ.get("CLAUDE_ENV_FILE")):
        return
    lines = []
    kind = record.read_text(encoding="utf-8").strip() if record.is_file() else ""
    if kind in ("read", "build") and (token := read if kind == "read" else build):  # a builder with no token of its own holds what the local settings give it, as it did before
        lines.append(f"export {' '.join(f'{key}={shlex.quote(token)}' for key in TOKEN_KEYS)}")
    if (extra := record.with_name(f"{session}.env")).is_file():
        lines.append(f"export {' '.join(f'{key}={shlex.quote(value)}' for key, value in json.loads(extra.read_text(encoding='utf-8')).items())}")
    if lines:
        with os.fdopen(os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a", encoding="utf-8") as out:
            os.fchmod(out.fileno(), 0o600)  # a file made earlier at 0644 keeps its mode
            out.write("\n".join(lines) + "\n")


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
    except (OSError, ValueError) as failed:
        print(f"workshop session-token: {failed}", file=sys.stderr)
    return 0  # a hook that fails leaves the agent on the token in the local settings, which can't write
