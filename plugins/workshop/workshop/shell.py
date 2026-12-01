"""Run external tools. Every tool workshop drives goes through run()."""

import json
import os
import subprocess
from pathlib import Path
from typing import Any


class ToolError(RuntimeError):
    pass


def write_private(path: Path, text: str) -> None:
    """A file only you can read from the moment it exists, as it can hold the agent token."""
    path.unlink(missing_ok=True)  # an old file would keep its mode, and a link would be written through
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        out.write(text)


def run(*argv: str, cwd: Path | str | None = None, stdin: str | None = None, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(argv, cwd=cwd, input=stdin, capture_output=True, text=True, env=env)
    if done.returncode != 0:
        raise ToolError(f"{argv[0]} {argv[1] if len(argv) > 1 else ''} failed: {done.stderr.strip()}")
    return done.stdout


def run_json(*argv: str, cwd: Path | str | None = None) -> Any:
    return json.loads(run(*argv, cwd=cwd))
