"""The check on the process that ran a command which acts for the person. docs/reference/safety.md has what it can't stop."""

import json
import os
import re
from collections.abc import Iterable
from pathlib import Path

from .pipeline import ID, OUTER_STATE, config, state_root


def refusal(argv: list[str]) -> str:
    """Why this command isn't run, or nothing. It is refused where a Claude session that started it is a run agent whose step doesn't grant it."""
    if not argv or argv[0] in ("acting-guard", "session-token", "label-check") or not (found := sessions()):  # hooks, run at each call, which load no feature file
        return ""
    from . import tools  # these here, as agent-bin/gh imports this module at each call
    from .session_token import held
    from .store import Store

    forms = [argv, [word for word in argv if word != "--json"]]  # some commands drop it before they act, and others take it as a word

    def acts(grant: Iterable[str] = ()) -> bool:
        return any(words and tools.refuses_words(words, grant) for words in forms)

    try:
        allow = config().get("agents", {}).get("allow", [])
    except (OSError, ValueError, AttributeError):
        allow = []  # a broken config must not lift the check
    tools.AGENT_ALLOW[:] = allow if isinstance(allow, list) else []
    if not acts():
        return ""
    states = list(dict.fromkeys([*([Path(os.environ[OUTER_STATE])] if os.environ.get(OUTER_STATE) else []), state_root()]))

    def in_run(cwd: str) -> bool:
        trees = [run.worktree for state in states for run in Store(state).all() if run.worktree and not run.landed]  # a blank one would resolve to the current folder
        return any(Path(cwd).resolve().is_relative_to(Path(tree).resolve()) for tree in trees)

    for session, cwd in found:
        try:
            why = held(session, states, [cwd or os.getcwd()], acts, in_run)  # where the session sits, as a `cd` of one command moves no session
        except (OSError, ValueError, AttributeError, TypeError, RuntimeError) as failed:
            why = f"Refused: the check can't tell whose session this is ({failed})."
        if why:
            return f"workshop: `workshop {argv[0]}` didn't run, for the Claude session {session or 'with no id'}. {why}"
    return ""


def in_lead_tab(root: Path) -> bool:
    """Whether the Principal ran this command. Its session sits in the folder of the tab, or has the proof that only the first hook of that tab leaves. A session that names no folder counts as in the one the command runs in."""
    home = (root / "lead").resolve()
    return any(Path(cwd or os.getcwd()).resolve() == home or session and (root / "agent-settings" / "sessions" / f"{session}.gh-check").exists() for session, cwd in sessions())


def sent_by_principal(root: Path) -> bool:
    """Whether the words of a command that no key or terminal gave are the Principal's. A session with no folder to read counts as its."""
    return in_lead_tab(root) or any(not cwd for _, cwd in sessions())


def sessions() -> list[tuple[str, str]]:
    """The id and folder of each Claude session this process runs under: every parent Claude Code holds a session file for, and the one the environment names. Either alone can be shaken off."""
    usual = Path.home() / ".claude" / "sessions"  # looked in too, so a CLAUDE_CONFIG_DIR set on the command hides no parent
    mine = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "sessions" if os.environ.get("CLAUDE_CONFIG_DIR") else usual
    found: list[tuple[str, str]] = []
    pid = os.getpid()
    while True:
        try:
            pid = int(_stat(pid)[1])
            if pid <= 1:
                break
            started = _stat(pid)[19]
        except (FileNotFoundError, ProcessLookupError):  # the parent has gone
            break
        for folder in dict.fromkeys([mine, usual, *_folder_of(pid)]):
            if (record := _session_file(folder / f"{pid}.json")) is not None:
                if record.get("procStart") in (None, started):  # else the file of an earlier process with this pid
                    found.append((_id(record.get("sessionId")), str(record.get("cwd") or "")))
    if (session := _id(os.environ.get("CLAUDE_CODE_SESSION_ID"))) and session not in (one for one, _ in found):
        from . import transcripts

        records = ((path.stem, _session_file(path)) for folder in dict.fromkeys([mine, usual]) for path in folder.glob("*.json"))
        live = [str(r.get("cwd") or "") for pid, r in records if r and r.get("sessionId") == session and r.get("procStart") and pid.isdigit() and r["procStart"] == transcripts.started(int(pid))]
        found += [(session, cwd) for cwd in live or [""]]  # a dead session's file says nothing of where this one sits
    return found


def _stat(pid: int) -> list[str]:
    """The fields of /proc/<pid>/stat after the name: the state, then the parent, with the start time at 19."""
    return Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()


def _folder_of(pid: int) -> list[Path]:
    """The session folder a parent names for itself, which a cleaned environment drops from ours."""
    try:
        environ = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
    except OSError:  # another user's process, such as sshd, and so no Claude session of yours
        return []
    return [Path(os.fsdecode(entry.partition(b"=")[2])) / "sessions" for entry in environ if entry.startswith(b"CLAUDE_CONFIG_DIR=")]


def _session_file(path: Path) -> dict | None:
    """What a session file holds, {} where it can't be read, as that is still a session, or None where there is none."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def _id(value: object) -> str:
    return value if isinstance(value, str) and re.fullmatch(ID, value) else ""
