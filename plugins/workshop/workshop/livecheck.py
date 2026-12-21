"""A live check: a release step that workshop runs itself on a scratch repo, with a config and a state folder of its own."""

import json
import os
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any

from .pipeline import config_path, state_root
from .store import Store

LINE = re.compile(r"^\s*[-*+] Live check: `(?P<recipe>[^`]+)` on `(?P<repo>[^`]+)`, \$(?P<budget>\d+(?:\.\d+)?)(?P<spans>(?:, with(?: `[^`]+`(?:,| and)?)+)?)\s*$")
SPAN = re.compile(r"`([^`]+)`")
KEYS = {"stack": bool, "pipeline": str, "max_active": int}  # a key that loosens the guard or runs shell never comes from ticket text
MAX_USD = 10.0
FOLDER = "live-checks"
OVER = "over-budget"  # in the check's folder once its runs were dropped for spending the budget
GUARDED = ("check.json", OVER, "config.toml")  # the files of a check that agents inside it must not edit


def person_config() -> dict[str, Any]:
    """The config of the person, read when a check is due. Nothing is spent where it can't be read."""
    try:
        return tomllib.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def split(lines: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """The live checks among release lines, and the lines left for a person. A line in any other form is a step by hand."""
    checks, by_hand = [], []
    for line in lines:
        found = LINE.match(line)
        if found:
            checks.append({"recipe": found["recipe"], "repo": found["repo"], "budget": float(found["budget"]), "overlay": SPAN.findall(found["spans"]), "line": line})
        else:
            by_hand.append(line)
    return checks, by_hand


def overlay_of(spans: list[str]) -> dict[str, Any]:
    """Each span as one key and value. Raises ValueError saying which span is wrong."""
    found: dict[str, Any] = {}
    for span in spans:
        try:
            one = tomllib.loads(span)
        except tomllib.TOMLDecodeError as bad:
            raise ValueError(f"`{span}` is not one `key = value` line.") from bad
        if len(one) != 1 or (key := next(iter(one))) not in KEYS or not isinstance(one[key], KEYS[key]) or isinstance(one[key], bool) != (KEYS[key] is bool):
            raise ValueError(f"`{span}` is not one of: " + ", ".join(f"`{k}` ({t.__name__})" for k, t in KEYS.items()) + ".")
        found |= one
    if "pipeline" in found and not re.fullmatch(r"[\w-]+", found["pipeline"]):
        raise ValueError(f"`pipeline = {found['pipeline']}` is not a pipeline name.")
    return found


def problem(cfg: dict[str, Any], check: dict[str, Any], recipe_found: bool) -> str:
    """Why this check can't start, or nothing. Workshop spends nothing until all five facts hold."""
    cap = float(cfg.get("live_check", {}).get("max_usd", MAX_USD))
    table = cfg.get("repos", {}).get(check["repo"])
    if table is None:
        return f"`{check['repo']}` is not a repo in the config."
    if table.get("scratch") is not True:
        return f"`{check['repo']}` does not set `scratch = true`, so a check can't run there."
    if not recipe_found:
        return f"`{check['recipe']}` is not in the repo at the merge commit."
    if not 0 < check["budget"] <= cap:
        return f"The budget of ${check['budget']:g} is not over $0 and at most `max_usd`, ${cap:g}."
    try:
        overlay_of(check["overlay"])
    except ValueError as bad:
        return str(bad)
    return ""


def folder(store: Store, repo: str, key: str) -> Path:
    return store.root / FOLDER / f"{repo}--{key}"


def state_home(where: Path) -> Path:
    """XDG_STATE_HOME for the check, so its workshop state is `state_home/workshop`."""
    return where / "state"


def inner(where: Path) -> Store:
    return Store(state_home(where) / "workshop")


OUTER_CONFIG, OUTER_STATE = "WORKSHOP_OUTER_CONFIG", "WORKSHOP_OUTER_STATE_ROOT"
OWN = ("WORKSHOP_CONFIG", "XDG_STATE_HOME", OUTER_CONFIG, OUTER_STATE)  # what a resumed agent of a check gets back from the session hook


def env_of(where: Path) -> dict[str, str]:
    """The inside workshop also gets the config and state it runs in, so the deny list of its agents covers them."""
    return {"WORKSHOP_CONFIG": str(where / "config.toml"), "XDG_STATE_HOME": str(state_home(where)), OUTER_CONFIG: str(config_path()), OUTER_STATE: str(state_root())}


def _dump(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")


def _key(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else _dump(k)


def _toml(path: str, table: dict[str, Any]) -> list[str]:
    """One table as TOML: its plain values first, then each sub-table and array of tables."""
    plain = {k: v for k, v in table.items() if not isinstance(v, dict) and not (isinstance(v, list) and v and all(isinstance(i, dict) for i in v))}
    out = [f"[{path}]", *(f"{_key(k)} = {_dump(v)}" for k, v in plain.items()), ""]
    for k, v in table.items():
        if isinstance(v, dict):
            out += _toml(f"{path}.{_key(k)}", v)
        elif k not in plain:
            for item in v:
                out += [f"[[{path}.{_key(k)}]]", *(f"{_key(a)} = {_dump(b)}" for a, b in item.items()), ""]
    return out


GITHUB_KEYS = ("agent_token_file", "read_only_token_file")  # paths only, so agents in a check never fall back to the gh login of the person


def write_config(where: Path, name: str, table: dict[str, Any], overlay: dict[str, Any], github: dict[str, Any] | None = None) -> Path:
    """The config of a check: one repo table, the scratch repo's, with no token, the `ticket` pipeline and one run at a time unless the overlay says more. It keeps the token file paths of `[github]`. Mode 600."""
    kept = {k: v for k, v in table.items() if k not in ("token", "scratch")}
    made = {**kept, "pipeline": "ticket", "max_active": 1, **overlay}
    files = {k: v for k, v in (github or {}).items() if k in GITHUB_KEYS}
    text = "\n".join(["max_active = 1", "", "[live_check]", "inside = true", "", *(_toml("github", files) if files else []), *_toml(f"repos.{_key(name)}", made)])
    where.mkdir(parents=True, exist_ok=True)
    path = where / "config.toml"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as out:
        out.write(text)
    path.chmod(0o600)
    return path


def read_check(where: Path) -> dict[str, Any] | None:
    """The `check.json` of a check, or None where it is missing or unreadable, so one bad check stops no other run."""
    try:
        found = json.loads((where / "check.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def behind_reason(repo: Path, commit: str) -> str:
    """Why the check must wait: workshop is installed from this checkout and it doesn't yet hold the commit. Empty otherwise."""
    here = Path(__file__).resolve().parent

    def git(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)

    top = git("rev-parse", "--show-toplevel", cwd=here)
    if top.returncode != 0 or Path(top.stdout.strip()).resolve() != repo.resolve():
        return ""
    if git("merge-base", "--is-ancestor", commit, "HEAD", cwd=repo).returncode == 0:
        return ""
    return f"The installed workshop does not hold the merge commit `{commit}` yet."


def installed_commit() -> str:
    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent, capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else "unknown"
