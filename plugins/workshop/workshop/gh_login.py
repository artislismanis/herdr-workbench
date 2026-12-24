"""How the `gh` and `git` of an agent get its token, for one call at a time: docs/reference/safety.md, "A token that can't act as you". agent-bin/gh imports this module at each call, so keep its imports few."""

import os
import shlex
import shutil
import signal
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .pipeline import OUTER_STATE, config, state_root

BIN = Path(__file__).resolve().parents[1] / "agent-bin"
STAND_INS = (BIN.name, "lead-bin")
TOKEN_KEYS = ("GH_TOKEN", "GITHUB_TOKEN")
FILE_KEYS = ("agent_token_file", "read_only_token_file", "lead_token_file")
MADE_UP = "workshop-hands-gh-a-token-at-each-call"  # no secret. Without a value here, gh looks for your login in the keyring
NEW_SESSION = "WORKSHOP_NEW_SESSION"  # what the hook records a session with no record as. The settings an agent started with win over the local ones here
NO_LOGIN = "no-gh-login"  # an empty folder, in place of the one that holds your login


def token_env(token: str) -> dict[str, str]:
    """What gives one process this token in place of your gh login, or nothing without one. Both names, so a script that reads the other one gets it too."""
    return dict.fromkeys(TOKEN_KEYS, token) if token else {}


def git_asks(helper: str) -> dict[str, str]:
    """The environment that has git ask this helper for a GitHub login, and none that it was set up with."""
    key = "credential.https://github.com.helper"
    return {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": key, "GIT_CONFIG_VALUE_0": "", "GIT_CONFIG_KEY_1": key, "GIT_CONFIG_VALUE_1": helper}


def agent_env() -> dict[str, str]:
    """What an agent with a token starts with. It holds no secret, and a call that misses the stand-in finds no login. The blank one keeps yours from its hooks and MCP servers."""
    empty = Path(os.path.abspath(state_root())) / NO_LOGIN
    empty.mkdir(parents=True, exist_ok=True)
    return {"GH_TOKEN": MADE_UP, "GITHUB_TOKEN": "", "GH_CONFIG_DIR": str(empty)} | git_asks(f"!{shlex.quote(str(BIN / 'gh'))} auth git-credential")


def ours(env: Mapping[str, str]) -> bool:
    return env.get("GH_TOKEN") == MADE_UP or Path(env.get("GH_CONFIG_DIR", "")).name == NO_LOGIN


def without(env: Mapping[str, str]) -> dict[str, str]:
    """An environment less any GitHub token, and less what the settings of an agent and the stand-ins put in it."""
    drop = {*TOKEN_KEYS, *(("GH_CONFIG_DIR", NEW_SESSION, *git_asks("")) if ours(env) else ())}
    return {key: past(value) if key == "PATH" else value for key, value in env.items() if key not in drop}


def past(path: str) -> str:
    """PATH without the stand-ins, those of another copy of workshop too."""
    return os.pathsep.join(folder for folder in path.split(os.pathsep) if Path(folder).name not in STAND_INS)


def shell_lines(folder: Path, agent: bool) -> str:
    """Lines the shell of a session runs before each command: they put the stand-in in this folder first on PATH, and for an agent with a token set what it starts with."""
    first = shlex.quote(str(folder))
    exports = " ".join(f"{key}={shlex.quote(value)}" for key, value in agent_env().items() if key != "GITHUB_TOKEN") if agent else ""
    return (f"unset GITHUB_TOKEN\nexport {exports}\n" if agent else "") + f'case "$PATH" in {first}:*) ;; *) export PATH={first}:"$PATH";; esac\n'


def session_records(root: Path) -> Path:
    return Path(os.environ.get(OUTER_STATE) or root) / "agent-settings" / "sessions"  # a resume runs the hook on the outer state


def record_new(session: str, kind: str) -> None:
    """Records a session that has no record, by its hook, as one after a `/clear` or a resumed lead has an id workshop didn't give it. An agent that workshop started stays what it was, and is never made a lead."""
    record = session_records(state_root()) / session
    if not record.exists() and not (kind == "lead" and record.with_name(f"{session}.guard").exists()):
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(kind, encoding="utf-8")


def read_token(cfg: Mapping[str, Any], key: str) -> str:
    github = cfg.get("github", {})
    if not isinstance(github, dict):
        raise ValueError("github must be a table")
    if key not in github:
        return ""
    named = github[key]
    if not isinstance(named, str) or not (path := Path(named).expanduser()).is_absolute():
        raise ValueError(f"github.{key} must be a full path, or one from ~")
    try:
        found = path.read_text(encoding="utf-8").split()
    except UnicodeError:
        raise ValueError(f"github.{key}: {path} isn't text") from None
    except OSError as failed:
        raise ValueError(f"github.{key}: can't read {path}: {failed.strerror}") from None
    if len(found) != 1:
        raise ValueError(f"github.{key}: {path} must hold one token and nothing else")
    return found[0]


def token_of(session: str) -> str:
    """The token of a session, by the record of its kind that workshop wrote, or "" for "login", a builder that started on your login as only the read-only key was set. "read-build" is a reader that started with the token of a builder, as no other was set. "build" is a builder from an older version. With the agent key gone it gets the read-only token, as its settings gave it there. Where the key a session started with is gone, it gets no token with more rights. One with no record gets the read-only token or none."""
    record = session_records(state_root()) / session
    kind = record.read_text(encoding="utf-8").strip() if session and record.is_file() else ""
    build, read, lead = FILE_KEYS
    if kind == "login":
        return ""
    cfg = config()
    for key in {"lead": (lead,), "builder": (build,), "build": (build, read), "read": (read,), "read-build": (build, read)}.get(kind, (read,)):
        if token := read_token(cfg, key):
            return token
    raise ValueError("the config names no token file for this agent, or not the one it started with")


def callers_token() -> str:
    """The token of the nearest Claude session this process runs under."""
    from .acting import sessions  # here, as acting imports modules that import this one

    return token_of(next((session for session, _ in sessions()), ""))


def become_gh(words: list[str], agent: bool = True) -> int:
    """Becomes the real `gh`, with the token of the session that called it where that is an agent with one. Where its token can't be read such a call fails, as it would run on your login."""
    path = past(os.environ.get("PATH", os.defpath))
    if not (gh := shutil.which("gh", path=path)):
        print("gh: command not found", file=sys.stderr)
        return 127
    env = os.environ | {"PATH": path}
    if agent or ours(env):
        try:
            token = callers_token()
        except (OSError, ValueError, AttributeError, TypeError) as failed:
            print(f"gh didn't run, as workshop has no token to give it: {failed}", file=sys.stderr)
            return 1
        env = env | token_env(token) if token else without(env) if ours(env) else env
        if Path(env.get("GH_CONFIG_DIR", "")).name == NO_LOGIN:
            del env["GH_CONFIG_DIR"]  # so your aliases and settings hold
    for ignored in (signal.SIGPIPE, signal.SIGXFSZ):  # Python ignores both, and `gh` would inherit that
        signal.signal(ignored, signal.SIG_DFL)
    os.execve(gh, ["gh", *words], env)
