"""The SessionStart hook that gives a resumed agent the token of its own kind."""

import json
import os
import re
import shlex
import sys
from pathlib import Path

from .tools import TOKEN_KEYS

ID = r"[\w-]+"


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


def main(root: Path, build: str, read: str) -> int:
    try:
        session_token(root, build, read, sys.stdin.read(), dict(os.environ))
    except (OSError, ValueError) as failed:
        print(f"workshop session-token: {failed}", file=sys.stderr)
    return 0  # a hook that fails leaves the agent on the token in the local settings, which can't write
