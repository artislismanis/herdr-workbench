"""The check on the words `gh` gets in the Lead tab: features/without_me.md. lead-bin/gh imports this module at each call, so keep its imports few."""

import csv
import json
import os
import re
import shlex
import shutil
import signal
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from .pipeline import ID, config, state_root

STAND_INS = Path(__file__).resolve().parents[1] / "lead-bin"
REFUSED = "Refused: queue a ticket with `workshop queue <repo>/<key>`, which holds it to the settings of the repo."
API_WRITES = re.compile(r"\bapi\b.*(?:\s-[a-z]*[fx]|--(?:raw-)?field|--input|--method|graphql)", re.S)


def labels_in(cfg: Mapping[str, Any]) -> set[str]:
    return {str(entry.get("label", repo.get("label", "ai"))).lower() for repo in cfg.get("repos", {}).values() for entry in repo.get("sources", [repo])}


def _values(word: str) -> Iterator[str]:
    """All that a word could give a label flag as its value."""
    yield word
    if not word.startswith("--remove-label="):  # `--remove-label=ai` passes: features/without_me.md
        yield word.partition("=")[2]
    if word.startswith("-") and not word.startswith("--"):
        yield from (word[at:] for at, letter in enumerate(word, 1) if letter == "l")


def _removed(before: str, word: str) -> bool:
    """Whether a word is the label that `--remove-label` takes off."""
    return before == "--remove-label" and not word.startswith("-")


def _label_flag(word: str) -> bool:
    return word.partition("=")[0] in ("--label", "--add-label") or word.startswith("-") and not word.startswith("--") and "l" in word


def refused(words: list[str], labels: set[str] | None) -> bool:
    """Whether `gh` with these words could put a delivery label on a ticket or PR. It reads no order, as `gh` can give a flag a word from past the command words. With no labels to go by, any label flag counts."""
    held = set(words)
    text = f"api {' '.join(words)}".lower()
    if "api" in held and "label" in text and API_WRITES.search(text) or "label" in held and held & {"edit", "clone"}:
        return True
    if not (held & {"issue", "pr"} and held & {"create", "new", "edit"}):
        return False
    if labels is None:
        return any(map(_label_flag, words))
    values = (value for before, word in zip(["", *words], words) if not _removed(before, word) for value in _values(word))
    return any(name.strip().lower() in labels for value in values for row in csv.reader(value.splitlines()) for name in row)  # gh reads a list as CSV


def past(path: str) -> str:
    """PATH without the stand-ins, those of another copy of workshop too."""
    return os.pathsep.join(folder for folder in path.split(os.pathsep) if Path(folder).name != STAND_INS.name)


def stand_in(words: list[str]) -> int:
    """Refuses the call, or becomes the real `gh`."""
    unread = ""
    try:
        labels = labels_in(config())
    except (OSError, ValueError, AttributeError, TypeError) as failed:
        labels, unread = None, f" Workshop can't read its config, so it refuses any label ({failed})."
    if refused(words, labels):
        print(REFUSED + unread, file=sys.stderr)
        return 1
    path = past(os.environ.get("PATH", os.defpath))
    if not (gh := shutil.which("gh", path=path)):
        print("gh: command not found", file=sys.stderr)
        return 127
    for ignored in (signal.SIGPIPE, signal.SIGXFSZ):  # Python ignores both, and `gh` would inherit that
        signal.signal(ignored, signal.SIG_DFL)
    os.execve(gh, ["gh", *words], os.environ | {"PATH": path})


def _proof(session: str) -> Path:
    return state_root() / "agent-settings" / "sessions" / f"{session}.gh-check"


def proven(session: str) -> bool:
    """Whether a shell has found the stand-in first on `PATH` since this session started."""
    return bool(re.fullmatch(ID, session)) and _proof(session).exists()


def set_up(stdin: str, environ: Mapping[str, str]) -> None:
    """The SessionStart hook of the Lead tab. The shell runs its lines before each command. They leave the proof only where `gh` is the stand-in."""
    session = str(json.loads(stdin or "{}").get("session_id", ""))
    if not re.fullmatch(ID, session):
        return
    proof = _proof(session)
    proof.parent.mkdir(parents=True, exist_ok=True)
    proof.unlink(missing_ok=True)  # a resume may drop the lines, so an old proof must not count
    if target := environ.get("CLAUDE_ENV_FILE"):
        folder, gh, mark = (shlex.quote(str(path)) for path in (STAND_INS, STAND_INS / "gh", proof))
        with open(target, "a", encoding="utf-8") as out:
            out.write(f'export PATH={folder}:"$PATH"\nif [ "$(command -v gh)" = {gh} ]; then : >| {mark}; fi\n')
