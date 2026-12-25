"""The fixed-rule scanners run before the security step. Only a rule, a path and a line are kept from what they print, as the rest can hold a secret."""

import json
import os
import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .shell import ToolError, run

SECONDS = 60  # each, as a tick holds the lock while it waits
# No tokens: a scanner reads files an agent wrote.
KEPT_ENV = {"PATH", "HOME", "TMPDIR", "LANG", "XDG_CACHE_HOME", "XDG_DATA_HOME", "UV_CACHE_DIR", "UV_OFFLINE", "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy"}
GITLEAKS_FILES = (".gitleaks.toml", ".gitleaksignore")  # gitleaks obeys these in the folder it scans


@dataclass(frozen=True)
class Scanner:
    name: str
    tool: str  # what has to be on PATH
    argv: tuple[str, ...]
    takes: Callable[[Path], bool]
    read: Callable[[Any], list[tuple[str, int, str]]]  # path, line and rule of each finding in its JSON
    each_file: bool = True  # else it scans the folder


def _python(path: Path) -> bool:
    if path.suffix in (".py", ".pyi", ".pyw"):
        return True
    if path.suffix:
        return False
    with path.open("rb") as file:
        first = file.readline(200)
    return first.startswith(b"#!") and b"python" in first


def _workflow(path: Path) -> bool:
    return path.suffix in (".yml", ".yaml") and path.parent.parts[-2:] == (".github", "workflows")


def _ruff(found: Any) -> list[tuple[str, int, str]]:
    return [(f["filename"], f["location"]["row"], f["code"]) for f in found]


def _zizmor(found: Any) -> list[tuple[str, int, str]]:
    places = [(f["ident"], next((at for at in f["locations"] if at["symbolic"]["kind"] == "Primary"), f["locations"][0])) for f in found]
    return [(at["symbolic"]["key"]["Local"]["verbatim_path"], at["concrete"]["location"]["start_point"]["row"] + 1, rule) for rule, at in places]


def _gitleaks(found: Any) -> list[tuple[str, int, str]]:
    return [(f["File"], f["StartLine"], f["RuleID"]) for f in found]


SCANNERS = (
    # `dir` reads the files as they are. The config, set by scan, keeps a config in the change from being used.
    Scanner("gitleaks", "gitleaks", ("gitleaks", "dir", "--no-banner", "--redact=100", "--ignore-gitleaks-allow", "--exit-code", "0", "--report-format", "json", "--report-path", "-"), lambda path: True, _gitleaks, each_file=False),
    Scanner("zizmor", "uvx", ("uvx", "--no-config", "zizmor@1.33.1", "--offline", "--no-config", "--no-progress", "--strict-collection", "--no-exit-codes", "--format", "json-v1", "--"), _workflow, _zizmor),
    # S101 flags every assert, so test files would bury the rest.
    Scanner("ruff", "uvx", ("uvx", "--no-config", "ruff@0.17.6", "check", "--isolated", "--no-cache", "--ignore-noqa", "--select", "S", "--ignore", "S101", "--exit-zero", "--output-format", "json", "--"), _python, _ruff),
)


def safe_name(name: str) -> str:
    return "".join(c if c.isprintable() and c != "`" else "?" for c in name)  # someone else chose the name, and it goes in a report or a comment


def _copy(work: Path, tree: Path, names: list[str]) -> dict[str, str]:
    """Copies the changed files out of the worktree, so scanners leave nothing in it. Gives each copy's path, and the name it has in the change."""
    copies = {}
    for name in names:
        source = work / name
        if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(work.resolve()):
            continue  # a link could lead to a file of yours
        copy = f"{name}.scanned" if source.name in GITLEAKS_FILES else name
        (tree / copy).parent.mkdir(parents=True, exist_ok=True)
        text = source.read_bytes()
        if _workflow(Path(name)):  # zizmor has no flag to report what these comments hide
            text = re.sub(rb"#\s*zizmor\s*:", b"# ", text)
        (tree / copy).write_bytes(text)
        copies[copy] = name
    return copies


def _one(scanner: Scanner, tree: Path, config: Path, copies: dict[str, str], env: dict[str, str]) -> str:
    beside = tree.parent  # where they run, so a file in the change, such as one for mise, can't steer what starts
    if not shutil.which(scanner.tool):
        return f"- `{scanner.name}` skipped: `{scanner.tool}` is not on PATH"
    try:
        files = [f"{tree.name}/{copy}" for copy in copies if scanner.takes(tree / copy)]
        if not files:
            return f"- `{scanner.name}` had no changed file to check"
        found = []
        if scanner.each_file:  # ruff passes over a file that isn't UTF-8, with exit 0
            unread = [path for path in files if (data := (beside / path).read_bytes()).decode(errors="ignore").encode() != data]
            found = [f"- `{scanner.name}` skipped `{safe_name(copies[os.path.relpath(beside / path, tree)])}`, so nothing is known of it: it isn't UTF-8" for path in unread]
            files = [path for path in files if path not in unread]
            if not files:
                return "\n".join(sorted(found))
        more = files if scanner.each_file else ["--config", str(config), tree.name]
        for path, line, rule in scanner.read(json.loads(run(*scanner.argv, *more, cwd=beside, env=env, timeout=SECONDS))):
            name = copies[os.path.relpath(os.path.realpath(beside / path), os.path.realpath(tree))]
            if not re.fullmatch(r"[\w.-]{1,80}", rule):
                raise ValueError("odd rule name")
            found.append(f"- `{scanner.name}` `{rule}`: `{safe_name(name)}:{int(line)}`")
    except (ToolError, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):  # its words aren't passed on, as they can quote a file
        return f"- `{scanner.name}` skipped, so nothing is known: it failed, ran past {SECONDS} seconds or printed what workshop can't read"
    return "\n".join(sorted(set(found))) or f"- `{scanner.name}` found nothing"


def scan(work: Path, names: list[str]) -> str:
    """A line for each finding in these files, and for each scanner with none."""
    env = {key: value for key, value in os.environ.items() if key in KEPT_ENV}
    try:
        return _scan(work, names, env)
    except OSError:  # such as a full disk, which mustn't stop the run
        return "- Every scanner skipped, so nothing is known: workshop couldn't copy the changed files"


def _scan(work: Path, names: list[str], env: dict[str, str]) -> str:
    with tempfile.TemporaryDirectory() as folder:
        tree, config = Path(folder) / "tree", Path(folder) / "gitleaks.toml"
        tree.mkdir()
        config.write_text("[extend]\nuseDefault = true\n", encoding="utf-8")
        copies = _copy(work, tree, names)
        return "\n".join(_one(scanner, tree, config, copies, env) for scanner in SCANNERS)
