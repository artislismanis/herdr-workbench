"""Reads of GitHub's REST API that send the `ETag` of their last answer. GitHub takes no point where nothing changed: features/github_limit.md."""

import contextlib
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

from .pipeline import state_root
from .shell import Unchanged, run

FOLDER = "etags"  # a file for each read, so two processes never write over each other's
UNUSED = 24 * 60 * 60  # seconds an answer stays with nobody asking for it, as each commit has its own


def read(path: str, shape: Any, cwd: Path | None = None) -> Any:
    """GitHub is asked each time, and its last answer comes back only where it says nothing changed. `shape` names the fields to keep, as `cut` reads it."""
    where = str(cwd.resolve()) if cwd else ""  # gh fills in {owner}/{repo} from the folder
    saved = state_root() / FOLDER / f"{hashlib.sha256(json.dumps([where, path, shape]).encode()).hexdigest()}.json"
    etag, answer = _last(saved)
    try:
        head, _, body = run("gh", "api", path, "-i", *(["-H", f"If-None-Match: {etag}"] if etag else []), cwd=cwd).partition("\n\n")
        answer = cut(json.loads(body), shape)
        etag = next((value.strip() for name, _, value in (line.partition(":") for line in head.splitlines()) if name.lower() == "etag"), "")
    except Unchanged:
        pass  # the last answer stands, and is saved again so it stays another day
    try:
        _save(saved, {"etag": etag, "answer": answer})
    except OSError as failed:  # the answer is live all the same, and the next read is a full one
        print(f"workshop: an answer of GitHub isn't saved: {failed}", file=sys.stderr)
    return answer


def cut(value: Any, shape: Any) -> Any:
    """The fields `shape` names: a list holds the shape of each item, a dict the shape of each field, and None keeps a value whole."""
    if isinstance(shape, list):
        return [cut(item, shape[0]) for item in value]
    return {name: cut(value[name], inner) for name, inner in shape.items() if name in value} if isinstance(shape, dict) else value


def _last(saved: Path) -> tuple[str, Any]:
    try:
        found = json.loads(saved.read_text(encoding="utf-8"))
        return found["etag"], found["answer"]
    except (OSError, ValueError, KeyError, TypeError):  # none, or a damaged one: a full read writes it again
        return "", None


def _save(saved: Path, found: dict[str, Any]) -> None:
    from .store import write_json  # here, as store.py loads the feature files

    saved.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    write_json(saved, found)
    for old in saved.parent.iterdir():
        with contextlib.suppress(FileNotFoundError):  # another process cleared it first
            if time.time() - old.stat().st_mtime > UNUSED:
                old.unlink()
