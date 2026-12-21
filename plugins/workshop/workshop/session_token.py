"""The SessionStart hook that gives a resumed agent the token of its own kind."""

import json
import os
import re
import shlex
import sys
from pathlib import Path

from .livecheck import OUTER_CONFIG, OUTER_STATE, OWN
from .shell import write_private
from .tools import KIND_VAR, TOKEN_KEYS


def session_token(root: Path, build: str, read: str, stdin: str, environ: dict[str, str]) -> None:
    """An agent started by flag says its kind in the environment, and the hook records it by session id. A resume has no flags, so the hook finds the record and gives the token of that kind. A session with no record, such as yours, is left as it is."""
    session = str(json.loads(stdin or "{}").get("session_id", ""))
    if not re.fullmatch(r"[\w-]+", session):
        return
    record = Path(environ.get(OUTER_STATE) or root) / "agent-settings" / "sessions" / session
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


def main(root: Path, build: str, read: str) -> int:
    try:
        session_token(root, build, read, sys.stdin.read(), dict(os.environ))
    except (OSError, ValueError) as failed:
        print(f"workshop session-token: {failed}", file=sys.stderr)
    return 0  # a hook that fails leaves the agent on the token in the local settings, which can't write
