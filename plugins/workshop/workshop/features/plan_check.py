"""The plan check: the parts of files each PR changed against the ones its plan named, and the clashes the file hold let through."""

import ast
import posixpath
import re
import time
from pathlib import Path
from typing import Any

from .. import pack
from ..engine_base import STOPS, _within, delivers, files_of, shared
from ..events import Event, Field
from ..store import Run, stamp

PYTHON = ".py"
MARKDOWN = (".md", ".mdx")
SCRIPTS = (".sh", ".bash", ".zsh", ".bats", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", "")
SLASH = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".c", ".h", ".cpp", ".css", ".swift", ".kt")
HASH = (PYTHON, ".sh", ".bash", ".zsh", ".bats", ".toml", ".yaml", ".yml", ".rb", "")
COMMENTS = {**dict.fromkeys(SLASH, r"//|/\*|\*\s|\*/|\*$"), **dict.fromkeys(HASH, "#"), **dict.fromkeys(MARKDOWN, "<!--.*-->$")}
IMPORT = re.compile(r"(import|from\s+\S+\s+import|#include)\b|(source|use|\.)\s+(?![\s=:])|(const|let|var)\s.*=\s*require\(")
HEADING = re.compile(r" {0,3}#{1,6}\s+(.*?)(\s+#+)?\s*$")
FENCE = re.compile(r" {0,3}(```|~~~)")
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")

Span = tuple[int, int, str]  # first line, last line and name


def anchor(heading: str) -> str:
    """The anchor GitHub gives a heading, less the number it adds to a repeat."""
    return re.sub(r"[^\w\- ]", "", LINK.sub(r"\1", heading).lower()).replace(" ", "-")


def sections(lines: list[str]) -> list[Span]:
    heads, fence, seen = [], "", {}
    for number, line in enumerate(lines, 1):
        if marked := FENCE.match(line):
            fence = "" if fence == marked[1] else fence or marked[1]
        elif not fence and (found := HEADING.match(line)):
            name = anchor(found[1])
            seen[name] = seen.get(name, -1) + 1
            heads.append((number, f"{name}-{seen[name]}" if seen[name] else name))
    return [(start, end - 1, name) for (start, name), (end, _) in zip(heads, [*heads[1:], (len(lines) + 1, "")])]


def assigned(node: ast.AST) -> list[Span]:
    """A top-level name, and each entry of a dict with text keys under it."""
    targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
    found = []
    for name in (t.id for t in targets if isinstance(t, ast.Name)):
        found.append((node.lineno, node.end_lineno, name))
        if isinstance(node.value, ast.Dict):
            for key, value in zip(node.value.keys, node.value.values):
                if isinstance(key, ast.Constant) and isinstance(key.value, str) and re.fullmatch(r"[\w-]+", key.value):
                    found.append((key.lineno, value.end_lineno, f"{name}.{key.value}"))
    return found


def python_spans(module: ast.AST) -> tuple[list[Span], set[int]]:
    """The spans of a module's names, and the lines its imports take."""
    spans = [(pack.first_line(node), node.end_lineno, name) for node, name, _ in pack.definitions(module)]
    imports: set[int] = set()
    queue: list[ast.AST] = [module]
    while queue:
        node = queue.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imports.update(range(node.lineno, node.end_lineno + 1))
        spans += assigned(node)
        queue += pack.statements(node)
    return spans, imports


def names_at(spans: list[Span], line: int) -> set[str]:
    """The names of the smallest span round a line. A one-line dict gives its own name, not those of its entries."""
    around = [(end - start, -start, name) for start, end, name in spans if start <= line <= end]
    if not around:
        return set()
    best = min(around)[:2]
    tied = {name for *size, name in around if tuple(size) == best}
    return {name for name in tied if not any(name.startswith(f"{other}.") for other in tied)}


def parts(tree: pack.Tree, path: str, ranges: list[tuple[int, int]]) -> set[str]:
    """The parts the changed lines of one side fall in: `path#name`, or the bare path for a line in no name."""
    text = tree.read([path]).get(path)
    suffix = posixpath.splitext(path)[1].lower()
    if text is None:
        return {path}
    lines, imports = re.split(r"\r\n|\r|\n", text), None
    if suffix == PYTHON:
        if not (parsed := tree.python([path]).get(path)):
            return {path}
        spans, imports = python_spans(parsed[2])
    elif suffix in MARKDOWN:
        spans, imports = sections(lines), set()
    else:
        spans = [(at + 1, end + 1, name) for at, end, name in pack.script_functions(lines, tree) if not lines[at].rstrip().endswith(";")] if suffix in SCRIPTS else []
    found = set()
    for first, count in ranges:
        for number in range(first, first + count):
            tree.in_time()
            if not (line := lines[number - 1].strip()):
                continue
            if names := names_at(spans, number):
                found |= {f"{path}#{name}" for name in names}
            elif not (suffix in COMMENTS and re.match(COMMENTS[suffix], line)) and not (number in imports if imports is not None else suffix in SCRIPTS + SLASH and IMPORT.match(line)):
                found.add(path)
    return found


def changed(work: Path, base: str) -> list[str]:
    """What the branch changes since it left `base`, both sides of each file. A new, deleted or renamed file is its bare path."""
    deadline = time.monotonic() + pack.SECONDS
    tip = pack.Tree(work, "HEAD", (), deadline)
    old = pack.Tree(work, tip.git("merge-base", f"origin/{base}", "HEAD").strip(), (), deadline)
    said = tip.git("diff", "--name-status", "-z", "-M", "--no-ext-diff", old.tree, tip.tree).split("\0")[:-1]
    found: set[str] = set()
    at = 0
    while at < len(said):
        status, path = said[at][0], said[at + 1]
        at += 2
        if status in "RC":
            found |= {path, said[at]}
            at += 1
        elif status != "M":
            found.add(path)
        else:
            diff = tip.git("diff", "-U0", "--no-ext-diff", "--no-textconv", f"{old.tree}:{path}", f"{tip.tree}:{path}")
            if not pack.HUNK.search(diff):
                found.add(path)
            for tree, ranges in zip((old, tip), pack.changed_lines(diff)):
                found |= parts(tree, path, ranges)
    return sorted(found)


def pr_opened(engine: Any, run: Run, work: Path) -> None:
    """Only a measure, so a failure never stops the PR."""
    if not delivers(run):
        return
    try:
        planned, found = files_of(engine.store, run), engine.tools.changed_parts(work, run.base)
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"plan check: {failed}")
        return
    missed = [part for part in found if not any(_within(part, plan) for plan in planned)]
    unused = [plan for plan in planned if not any(_within(part, plan) for part in found)]
    engine.store.event(run, "plan_checked", planned=planned, changed=found, missed=missed, unused=unused, until=engine.overlap_waits_for(run))


def files(entries: list[str]) -> set[str]:
    return {entry.partition("#")[0] for entry in entries}


def merged_at(event: dict[str, Any]) -> float:
    return event.get("merged_at") or stamp(event["at"])


def clashes(events: list[dict[str, Any]]) -> dict[str, int]:
    """Counts of PRs that needed a conflict fix the hold did not prevent, as plan_check.md defines them."""
    if not any(e["type"] == "plan_checked" for e in events):
        return {"total": 0, "wrong_list": 0}
    checked: dict[tuple[str, str], dict[str, Any]] = {}
    numbered: dict[tuple[str, str], tuple[str, str]] = {}
    claimed: dict[tuple[str, str], float] = {}
    started: dict[tuple[str, str], float] = {}
    merged: dict[tuple[str, str], float] = {}
    fixed: dict[tuple[str, str], float] = {}
    for e in events:
        run = e["repo"], e["key"]
        if e["type"] == "plan_checked":
            checked[run] = e
        elif e["type"] == "claimed":
            claimed[run] = stamp(e["at"])
            started.pop(run, None)
            if found := re.fullmatch(r"conflict-(\d+)", e["key"]):
                fixed[e["repo"], found[1]] = stamp(e["at"])
        elif e["type"] == "step":
            if e.get("pr"):
                numbered[e["repo"], e["pr"].rstrip("/").rsplit("/", 1)[-1]] = run
            if e["step"] == "implement" and e["state"] == "running":
                started.setdefault(run, stamp(e["at"]))
        elif e["type"] == "merged":
            merged[run] = merged_at(e)

    def built(run: tuple[str, str]) -> tuple[float, float]:
        e = checked[run]
        return started[run], stamp(e["at"]) if e["until"] == "pr" else merged.get(run, float("inf"))

    total = wrong = 0
    for pr, when in fixed.items():
        ours = numbered.get(pr)
        if ours not in checked or ours not in started:
            continue
        a, (start, end) = checked[ours], built(ours)
        lists = []
        for theirs, b in checked.items():
            if theirs == ours or theirs[0] != ours[0] or theirs not in started or merged.get(theirs, float("inf")) > when:
                continue
            both = files(a["changed"]) & files(b["changed"])
            other_start, other_end = built(theirs)
            if both and start < other_end and other_start < end and not shared(a["planned"], b["planned"]):
                lists.append(bool(both & files(a["missed"] + b["missed"])))
        total += bool(lists)
        wrong += any(lists)
    return {"total": total, "wrong_list": wrong}


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"clashes": clashes(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    if not any(e["type"] == "plan_checked" for e in events):
        return []
    found = clashes(events)
    return [f"Clashes the file hold let through: {found['total']}, {found['wrong_list']} of them from a wrong list"]


EVENTS = {
    "plan_checked": Event(
        "2026-12-22",
        "A delivery opened its PR, and workshop compared the parts its branch changes with the ones its plan named. A part is `path#name`, or a bare path.",
        {
            "planned": Field("the list the file hold read, from the design talk or the `FILES:` line, empty where there was none"),
            "changed": Field("the parts the branch changes"),
            "missed": Field("those in `changed` that no planned name holds"),
            "unused": Field("those in `planned` with nothing changed"),
            "until": Field("`pr` or `merge`, the repo's `overlap_waits_for`"),
        },
    )
}
