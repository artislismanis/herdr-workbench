"""Run external tools. Every tool workshop drives goes through run()."""

import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any


OFFLINE = re.compile(r"error connecting to|no such host|connection refused|TLS handshake timeout|dial tcp.*(i/o timeout|connection timed out)")  # before the request leaves, so a retry can't post twice
GH_TRIES = 3  # a few seconds in all, as a tick holds the lock while it waits


class ToolError(RuntimeError):
    pass


class Offline(ToolError):
    """gh couldn't reach GitHub, which passes. An answer from GitHub, such as a 4xx, is a plain ToolError."""


def write_private(path: Path, text: str) -> None:
    """A file only you can read from the moment it exists, as it can hold the agent token."""
    path.unlink(missing_ok=True)  # an old file would keep its mode, and a link would be written through
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        out.write(text)


def run(*argv: str, cwd: Path | str | None = None, stdin: str | None = None, env: dict[str, str] | None = None) -> str:
    for tried in range(1, GH_TRIES + 1):
        done = subprocess.run(argv, cwd=cwd, input=stdin, capture_output=True, text=True, env=env)
        offline = done.returncode != 0 and argv[0] == "gh" and bool(OFFLINE.search(done.stderr))
        if not offline or tried == GH_TRIES:
            break
        time.sleep(tried)
    if done.returncode != 0:
        raise (Offline if offline else ToolError)(f"{argv[0]} {argv[1] if len(argv) > 1 else ''} failed: {done.stderr.strip()}")
    return done.stdout


def run_json(*argv: str, cwd: Path | str | None = None) -> Any:
    return json.loads(run(*argv, cwd=cwd))
