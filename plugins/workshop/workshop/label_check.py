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
VALUED = "abBFHmpRrTt"  # the short flags of a create or an edit that take a value, `-l` aside
# The long ones, `--label` and `--add-label` aside: features/without_me.md.
VALUED_LONG = frozenset(
    "--add-assignee --add-blocked-by --add-blocking --add-project --add-reviewer --add-sub-issue --assignee --attach --base --blocked-by --blocking --body --body-file --head --milestone "
    "--parent --project --recover --remove-assignee --remove-blocked-by --remove-blocking --remove-label --remove-project --remove-reviewer --remove-sub-issue --repo --reviewer --template --title --type".split()
)


def labels_in(cfg: Mapping[str, Any]) -> set[str]:
    return {str(entry.get("label", repo.get("label", "ai"))).lower() for repo in cfg.get("repos", {}).values() for entry in repo.get("sources", [repo])}


def _command(words: list[str]) -> tuple[str, str]:
    """The two words that name the command. As in `gh`, `--flag` or `-f` on its own takes the next word, `--help` aside."""
    found: list[str] = []
    rest = iter(words)
    for word in rest:
        if word and not word.startswith("-"):
            found.append(word)
        elif word != "--help" and "=" not in word and (word.startswith("--") or len(word) == 2):
            next(rest, None)
    first, second = (*found, "", "")[:2]
    return first, second


def _added(words: list[str]) -> Iterator[str]:
    """Each value of a `--label` or `--add-label` flag, in any of its forms. The value of another flag is no flag, whatever it holds."""
    rest = iter(words)
    for word in rest:
        flag, equals, value = word.partition("=")
        if flag in ("--label", "--add-label"):
            yield value if equals else next(rest, "")
        elif word in VALUED_LONG:
            next(rest, None)
        elif word.startswith("-") and not word.startswith("--"):
            for at, letter in enumerate(word[1:], 2):
                if letter == "l":
                    yield word[at:].removeprefix("=") if word[at:] else next(rest, "")
                    break
                if letter in VALUED and not word[at:]:
                    next(rest, None)
                if letter in VALUED or letter == "=":  # `-w=t` is one flag and its value
                    break


def refused(words: list[str], labels: set[str] | None) -> bool:
    """Whether `gh` with these words could put a delivery label on a ticket or PR. With no labels to go by, any label counts."""
    noun, verb = _command(words)
    if noun == "api":
        text = f"api {' '.join(words)}".lower()
        return "label" in text and bool(API_WRITES.search(text))
    if noun == "label":
        return verb in ("edit", "clone")
    if noun not in ("issue", "pr") or verb not in ("create", "new", "edit"):
        return False
    added = {name.strip().lower() for value in _added(words) for row in csv.reader(value.splitlines()) for name in row}  # gh reads a list as CSV
    return bool(added if labels is None else added & labels)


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
