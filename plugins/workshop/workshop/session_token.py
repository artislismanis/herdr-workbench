"""The SessionStart hook that gives a resumed agent the token of its own kind."""

import json
import os
import re
import shlex
import sys
from pathlib import Path

from .shell import write_private
from .tools import KIND_VAR, TOKEN_KEYS, refuses_acting


def session_token(root: Path, build: str, read: str, stdin: str, environ: dict[str, str]) -> None:
    """An agent started by flag says its kind in the environment, and the hook records it by session id. A resume has no flags, so the hook finds the record and gives the token of that kind. A session with no record, such as yours, is left as it is."""
    session = str(json.loads(stdin or "{}").get("session_id", ""))
    if not re.fullmatch(r"[\w-]+", session):
        return
    record = root / "agent-settings" / "sessions" / session
    if (kind := environ.get(KIND_VAR, "")) in ("read", "build"):
        record.parent.mkdir(parents=True, exist_ok=True)
        write_private(record, kind)
        return
    if not record.is_file() or not (target := environ.get("CLAUDE_ENV_FILE")):
        return
    if not (token := read if record.read_text(encoding="utf-8").strip() == "read" else build):
        return  # a builder with no token of its own holds what the local settings give it, as it did before
    line = f"export {' '.join(f'{key}={shlex.quote(token)}' for key in TOKEN_KEYS)}"
    with open(target, "a", encoding="utf-8") as out:
        out.write(line + "\n")


def acting_guard(root: Path, stdin: str, environ: dict[str, str]) -> str:
    """The PreToolUse hook. A resumed run agent has lost its launch flags, and with them the acting rules. A session with a record and no kind in its environment is one, so it is refused the acting commands. Returns the refusal, or nothing."""
    event = json.loads(stdin or "{}")
    session = str(event.get("session_id", ""))
    command = (event.get("tool_input") or {}).get("command", "")
    if event.get("tool_name") != "Bash" or not isinstance(command, str) or environ.get(KIND_VAR) or not re.fullmatch(r"[\w-]+", session):
        return ""
    if (root / "agent-settings" / "sessions" / session).is_file() and refuses_acting(command):
        return "Refused: a run agent doesn't run workshop commands that act for the person, or herdr commands that type into a pane."
    return ""


def guard_main(root: Path) -> int:
    try:
        refusal = acting_guard(root, sys.stdin.read(), dict(os.environ))
    except (OSError, ValueError, AttributeError, TypeError) as failed:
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
