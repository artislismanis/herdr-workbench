"""The SessionStart hook that gives a resumed agent the token of its own kind."""

import json
import os
import re
import shlex
import sys
from pathlib import Path

from .livecheck import OUTER_CONFIG, OUTER_STATE, OWN
from .shell import write_private
from .tools import GRANT_VAR, KIND_VAR, ROLE_VAR, TOKEN_KEYS, refuses_acting


def session_token(root: Path, build: str, read: str, stdin: str, environ: dict[str, str]) -> None:
    """An agent started by flag says its role, grant and kind in the environment, and the hook records them by session id. A resume has no flags, so the hook finds the record and gives the token of that kind. A session with no record, such as yours, is left as it is."""
    session = str(json.loads(stdin or "{}").get("session_id", ""))
    if not re.fullmatch(r"[\w-]+", session):
        return
    record = Path(environ.get(OUTER_STATE) or root) / "agent-settings" / "sessions" / session
    write_guard_record(record.with_name(f"{session}.guard"), environ)
    own = {key: environ[key] for key in OWN if key in environ} if OUTER_CONFIG in environ else {}
    if (kind := environ.get(KIND_VAR, "")) in ("read", "build") or own:
        record.parent.mkdir(parents=True, exist_ok=True)
        write_private(record, kind)
        if own:
            write_private(record.with_name(f"{session}.env"), json.dumps(own))
        return
    if not record.is_file() or not (target := environ.get("CLAUDE_ENV_FILE")):
        return
    lines = []
    if (kind := record.read_text(encoding="utf-8").strip()) and (token := read if kind == "read" else build):  # a builder with no token of its own holds what the local settings give it, as it did before
        lines.append(f"export {' '.join(f'{key}={shlex.quote(token)}' for key in TOKEN_KEYS)}")
    if (extra := record.with_name(f"{session}.env")).is_file():
        lines.append(f"export {' '.join(f'{key}={shlex.quote(value)}' for key, value in json.loads(extra.read_text(encoding='utf-8')).items())}")
    if lines:
        with open(target, "a", encoding="utf-8") as out:
            out.write("\n".join(lines) + "\n")


def write_guard_record(guard: Path, environ: dict[str, str]) -> None:
    if (role := environ.get(ROLE_VAR)) and not guard.exists():  # the first record stands, so a later call can't change the role or the grant
        guard.parent.mkdir(parents=True, exist_ok=True)
        write_private(guard, json.dumps({"role": role, "grant": [c for c in environ.get(GRANT_VAR, "").split(",") if c]}))


def acting_guard(root: Path, stdin: str, environ: dict[str, str]) -> str:
    """The PreToolUse hook. A resumed run agent has lost its launch flags, and with them the acting rules. A session recorded as a run agent, with no role in its environment, is one, so it is refused the acting commands its step's grant leaves. A talk, or a session with no record, passes. Returns the refusal, or nothing."""
    event = json.loads(stdin or "{}")
    session = str(event.get("session_id", ""))
    command = (event.get("tool_input") or {}).get("command", "")
    if event.get("tool_name") != "Bash" or not isinstance(command, str) or not re.fullmatch(r"[\w-]+", session):
        return ""
    guard = Path(environ.get(OUTER_STATE) or root) / "agent-settings" / "sessions" / f"{session}.guard"
    if environ.get(ROLE_VAR):  # a run agent whose record failed to write at the start gets it here, or no Bash call
        try:
            write_guard_record(guard, environ)
        except OSError:
            return "Refused: the record of this run agent can't be written, so a resume could not tell it from your session."
        return ""
    try:
        record = json.loads(guard.read_text(encoding="utf-8"))
    except FileNotFoundError:
        folder = guard.parent
        if folder.is_dir() and not os.access(folder, os.W_OK | os.X_OK) and refuses_acting(command, ()):
            return "Refused: the record of run agents can't be written, so this session can't be told from a run agent."
        cwd = Path(str(event.get("cwd") or "/")).resolve()  # a run agent can move its record, so a session with none in a run worktree is read as one
        if cwd.is_relative_to((Path.home() / ".herdr" / "worktrees").resolve()) and refuses_acting(command, ()):
            return "Refused: no record says this session is yours, and it sits in a run worktree, so it is read as a run agent."
        return ""
    except OSError:  # a record that can't be read is not a record that isn't there
        return "Refused: the record of run agents can't be read, so this session can't be told from a run agent." if refuses_acting(command, ()) else ""
    if record.get("role") == "run" and refuses_acting(command, record.get("grant") or ()):
        return "Refused: a run agent doesn't run workshop commands that act for the person, or herdr commands that type into a pane."
    return ""


def guard_main(root: Path) -> int:
    try:
        refusal = acting_guard(root, sys.stdin.read(), dict(os.environ))
    except (OSError, ValueError, AttributeError, TypeError, RuntimeError) as failed:
        refusal = f"Refused: the guard can't read this call ({failed})."  # only exit 2 stops a command
    if refusal:
        print(refusal, file=sys.stderr)
        return 2
    return 0


def main(root: Path, build: str, read: str) -> int:
    try:
        session_token(root, build, read, sys.stdin.read(), dict(os.environ))
    except (OSError, ValueError) as failed:
        print(f"workshop session-token: {failed}", file=sys.stderr)
    return 0  # a hook that fails leaves the agent on the token in the local settings, which can't write
