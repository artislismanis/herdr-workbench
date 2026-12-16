"""The hidden acceptance tests: where they're kept, the deny rules and sandbox that keep other agents from them, and what their manifest must hold."""

import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

from .review import HEADING, fenced

STEP = "acceptance-tests"
FOLDER = "hidden-tests"  # in the run's folder, so never in git
MANIFEST = "manifest.json"
TREE = "tree"  # the test files, each at the path it takes in the worktree
# A file tool's rules don't bind the shell, and each part of a compound command is matched alone, so a full path would miss a relative one after `cd`.
BASH_RULE = f"Bash(*{FOLDER}*)"
# What a sandboxed shell reaches without asking: GitHub and the common package registries. Claude Code's auto mode judges any other host, and other modes ask.
DOMAINS = ("github.com", "*.github.com", "*.githubusercontent.com", "registry.npmjs.org", "pypi.org", "files.pythonhosted.org", "crates.io", "*.crates.io", "proxy.golang.org", "sum.golang.org", "rubygems.org", "repo.maven.apache.org")
TEMPS = ("/tmp", "/var/tmp")
CACHES = ("~/.cache", "~/.npm", "~/.local/share/uv", "~/.local/share/pnpm", "~/.cargo/registry", "~/.cargo/git", "~/go/pkg", "~/.m2", "~/.gradle")  # a sandboxed shell writes only where it's told
CODE_LINE = 20  # characters. A shorter line, such as an import, can be in a report by chance


def in_pipeline(pipeline: dict[str, Any]) -> bool:
    return any(step["id"] == STEP for step in pipeline["steps"])


def deny_rules(folder: Path) -> list[str]:
    """Edit covers every tool that writes a file, so the tests can't be changed either. The Bash rule refuses any command that names the folder."""
    return [*(f"{tool}(/{folder}/**)" for tool in ("Read", "Edit")), BASH_RULE]


def is_rule(rule: str) -> bool:
    return rule == BASH_RULE or rule.endswith(f"/{FOLDER}/**)")


def sandbox(folder: Path) -> dict[str, Any]:
    """Claude Code's sandbox settings that keep a shell from the folder however the command is spelled. The agent doesn't start without the sandbox, and can't run a command outside it."""
    return {
        "enabled": True,
        "failIfUnavailable": True,
        "allowUnsandboxedCommands": False,
        "filesystem": {"denyRead": [str(folder)], "allowWrite": [str(folder.parent), *TEMPS, *CACHES]},
        "network": {"allowedDomains": list(DOMAINS)},
    }


def is_sandbox(block: Any) -> bool:
    """Whether a settings file's sandbox block is one workshop wrote."""
    return isinstance(block, dict) and any(path.endswith(f"/{FOLDER}") for path in block.get("filesystem", {}).get("denyRead", []))


def openings(settings: dict[str, Any]) -> list[str]:
    """The sandbox settings here that would let a command past the block, as Claude Code merges them into an agent's. A Unix socket reaches herdr, which runs commands outside the sandbox."""
    block = settings.get("sandbox") or {}
    filesystem = block.get("filesystem") or {}
    found = {"sandbox.excludedCommands": block.get("excludedCommands"), "sandbox.filesystem.allowRead": filesystem.get("allowRead"), "sandbox.filesystem.disabled": filesystem.get("disabled"), "sandbox.network.allowAllUnixSockets": (block.get("network") or {}).get("allowAllUnixSockets")}
    return [name for name, value in found.items() if value]


def _rule(line: str) -> bool:
    """A table's `|---|` row."""
    return "-" in line and re.fullmatch(r"\|[|:\- \t]*", line) is not None


def done_lines(tasks: str) -> list[str]:
    """The top-level bullets under the task list's first `## Done…` or `## What done…` heading, each with the lines that carry it on. In a table, the first cell of each row under its header."""
    lines = tasks.splitlines()
    code = fenced(lines)  # a block left open runs to the end, so what's above it still counts
    marks = [(number, len(mark[1]), mark[2] or "") for number, line in enumerate(lines) if number not in code and (mark := HEADING.match(line))]
    start = next((number for number, level, words in marks if level == 2 and re.match(r"(?:what )?done\b", words, re.IGNORECASE)), None)
    if start is None:
        return []
    end = next((number for number, level, _ in marks if number > start and level <= 2), len(lines))
    body = ["" if number in code else lines[number] for number in range(start + 1, end)]
    found: list[str] = []
    table = False  # past a table's `|---|` row. Blank lines are passed over, so only other text ends it
    for at, line in enumerate(body):
        if not line.strip():
            continue
        if line.startswith("|"):
            header = not (at and body[at - 1].startswith("|")) and any(_rule(below) for below in body[at + 1 : at + 2])
            if _rule(line):
                table = True
            elif table and not header and not re.fullmatch(r"[| \t]+", line):
                found.append(re.split(r"(?<!\\)\|", line)[1].replace("\\|", "|").strip())
            continue
        table = False
        if bullet := re.match(r"(?:[-*+]|\d+[.)])\s+(.*)", line):
            found.append(bullet[1].strip())
        elif found and line[0].isspace():
            found[-1] += f" {line.strip()}"
    return found


def _test_file(tree: Path, name: Any) -> bool:
    if not isinstance(name, str) or not name or PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts:
        return False
    path = tree / name
    return path.is_file() and path.resolve().is_relative_to(tree.resolve())  # a link out of the tree isn't a test


def problems(folder: Path, tasks: str, report: str, brief: str = "") -> list[str]:
    """What's wrong with what the step left, each as a line for its agent."""
    try:
        manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as bad:
        return [f"`{folder / MANIFEST}` can't be read as JSON: {bad}"]
    entries = manifest.get("lines") if isinstance(manifest, dict) else None
    if not isinstance(entries, list) or not entries:
        return [f'`{MANIFEST}` must be an object whose "lines" is a list with an entry for each done line.']
    wanted = done_lines(tasks)
    tree, found, seen, files = folder / TREE, [], set(), []
    for entry in entries:
        number = entry.get("line") if isinstance(entry, dict) else None
        if type(number) is not int or number < 1 or (wanted and number > len(wanted)) or number in seen:
            found.append(f'Each entry needs its own "line", the number of a done line. This one doesn\'t: {json.dumps(entry)}')
            continue
        seen.add(number)
        if set(entry) == {"line", "reason"} and isinstance(entry["reason"], str) and entry["reason"].strip():
            continue
        if set(entry) != {"line", "files", "test"} or not isinstance(entry["files"], list) or not entry["files"] or not isinstance(entry["test"], str) or not entry["test"].strip():
            found.append(f'Line {number} needs either "files" and "test", or only a "reason".')
            continue
        for name in entry["files"]:
            if _test_file(tree, name):
                files.append(tree / name)
            else:
                found.append(f"Line {number}: {json.dumps(name)} isn't a file under `{tree}`, named by its path from the repo's root.")
    found += [f"Done line {n} has neither tests nor a reason: {text}" for n, text in enumerate(wanted, 1) if n not in seen]
    public = "\n".join([tasks, brief, *wanted])  # the builder reads these, so a test may quote them. `wanted` has each wrapped done line whole
    for path in dict.fromkeys(files):
        if any(len(code := line.strip()) >= CODE_LINE and code in report and code not in public for line in path.read_text(encoding="utf-8", errors="replace").splitlines()):
            found.append(f"The report holds a line of `{path.relative_to(tree)}`. The builder reads it, so take all test code out of it.")
    return found
