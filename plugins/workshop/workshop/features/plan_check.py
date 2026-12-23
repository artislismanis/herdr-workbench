"""The plan check: the parts of files each PR changed against the ones its plan named, and the clashes the file hold let through."""

import ast
import io
import re
import time
import tokenize
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .. import pack
from ..engine_base import NAMED, NAMED_PART, NEW, SHELL, _within, bare, delivers, files_of, shared, unmarked
from ..events import NAME, Event, Field
from ..store import Run, stamp

HEADING = re.compile(r" {0,3}#{1,6}\s(.*)")
FENCE = re.compile(r" {0,3}(`{3,}(?=[^`]*$)|~{3,})(.*)")
LINK = re.compile(r"\[([^\[\]]*)\]\([^)]*\)")
HARD = re.compile(r"""<<|\$'|\\$|\$\([^)]*(?:['"(]|$)|(?<![^\s;&)])\}\s*\S""")
PLAIN = re.compile(r"""(?:\\\S|'[^']*'|"(?:\\.|[^"\\`])*"|(?<=[^\s;&|()<>])#|[^'"\\#`])*(?:(?<!\S)#.*)?""")
OPENS = re.compile(r"(\{|\(\)|[;\s]\})\s*$")
SOURCE = re.compile(r"""\s*(source|\.)\s+("[^"]*"|'[^']*'|[^\s;&|<>"'`()]+)(\s+#.*)?\s*$""")

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)

Span = tuple[int, int, str]  # first line, last line and name


def anchor(heading: str) -> str:
    """The anchor GitHub gives a heading, less the number it adds to a repeat."""
    return re.sub(r"[^\w\- ]", "", LINK.sub(r"\1", heading).lower()).replace(" ", "-")


def title(heading: str) -> str:
    """A heading less its closing `#`s. No regex, as one takes seconds on a long run of spaces."""
    text = heading.strip()
    less = text.rstrip("#")
    return less.rstrip() if not less or less[-1].isspace() else text


def sections(lines: list[str]) -> list[Span]:
    heads, fence, seen = [], "", {}
    for number, line in enumerate(lines, 1):
        if marked := FENCE.match(line):
            if not fence:
                fence = marked[1]
            elif marked[1].startswith(fence) and not marked[2].strip():
                fence = ""
        elif not fence and (found := HEADING.match(line)):
            name = anchor(title(found[1]))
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


def outside_functions(module: ast.AST) -> Iterator[tuple[str, ast.AST]]:
    """Each statement outside any function, with the dotted name of the class it is in."""
    queue = [(module, "")]
    while queue:
        node, owner = queue.pop()
        for child in pack.statements(node):
            yield owner, child
            if isinstance(child, ast.ClassDef):
                queue.append((child, f"{owner}.{child.name}".lstrip(".")))
            elif not isinstance(child, FUNCTIONS):
                queue.append((child, owner))


def given(node: ast.AST) -> set[str]:
    """The names a statement gives a value or declares, less those of the statements under it."""
    if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
        return {node.name}
    under = pack.statements(node)
    inner = [one for child in ast.iter_child_nodes(node) if child not in under for one in ast.walk(child)]
    return {one.id for one in inner if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store)} | {one.asname or one.name for one in inner if isinstance(one, ast.alias)}


def names_in(module: ast.AST) -> dict[str, set[str]]:
    """By class outside any function, the names in its body. By top-level dict, its text keys."""
    found: dict[str, set[str]] = {}
    for owner, node in outside_functions(module):
        if owner:
            found.setdefault(owner, set()).update(given(node))
            continue
        for *_, name in assigned(node):
            holder, _, key = name.partition(".")
            if key:
                found.setdefault(holder, set()).add(key)
    return found


def is_new(name: str, before: dict[str, set[str]]) -> bool:
    """Whether a dotted name would be one more in a class or dict of `before`."""
    holder, _, last = name.rpartition(".")
    return holder in before and last not in before[holder]


def python_spans(module: ast.AST, before: dict[str, set[str]]) -> tuple[list[Span], set[int]]:
    """The spans of a module's names, and the lines its imports take. A class field, method or dict row that `before` lacks is marked `NEW`. What is inside a new method counts as the method."""
    defined = list(pack.definitions(module))
    methods = [name for node, name, _ in defined if isinstance(node, FUNCTIONS) and is_new(name, before)]
    spans = [(pack.first_line(node), node.end_lineno, next((m + NEW for m in methods if f"{name}.".startswith(f"{m}.")), name)) for node, name, _ in defined]
    imports: set[int] = set()
    for owner, node in outside_functions(module):
        if not owner:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imports.update(range(node.lineno, node.end_lineno + 1))
            spans += [(start, end, name + NEW * is_new(name, before)) for start, end, name in assigned(node)]
        elif isinstance(node, ast.stmt) and not isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            # each other statement counts as its class, so one that shares a line with a new field still holds
            field = [name for *_, name in assigned(node) if len(getattr(node, "targets", [node])) == 1 and is_new(f"{owner}.{name}", before)]
            spans.append((node.lineno, node.end_lineno, f"{owner}.{field[0]}{NEW}" if field else owner))
    return spans, imports


def names_at(spans: list[Span], line: int) -> set[str]:
    """The names of the smallest span round a line. A one-line dict gives its own name, not those of its entries."""
    around = [(end - start, -start, name) for start, end, name in spans if start <= line <= end]
    if not around:
        return set()
    best = min(around)[:2]
    tied = {name for *size, name in around if tuple(size) == best}
    return {name for name in tied if not any(name.startswith(f"{other}.") for other in tied)}


def python_comments(text: str) -> set[int]:
    """The lines that hold a comment and nothing else."""
    tokens = tokenize.generate_tokens(io.StringIO(text).readline)
    return {t.start[0] for t in tokens if t.type == tokenize.COMMENT and not t.line[: t.start[1]].strip()}


def plain_shell(tree: pack.Tree, path: str) -> bool:
    """Whether a shell file can be read line by line, as plan_check.md says."""
    if (text := tree.read([path]).get(path)) is None:
        return False
    lines = re.split(r"\r?\n", text)
    if any(HARD.search(line) or not PLAIN.fullmatch(line) for line in lines):
        return False
    closed = 0
    for at, end, _ in pack.script_functions(lines, tree):
        unclosed = not lines[end].rstrip().endswith("}")
        if at < closed or unclosed or not OPENS.search(lines[at]):
            return False
        closed = end + 1
    return True


def python_names(tree: pack.Tree, path: str) -> dict[str, set[str]]:
    """What `names_in` finds in a file, or nothing where it is no Python that can be read."""
    parsed = tree.python([path]).get(path) if path.lower().endswith(".py") else None
    return names_in(parsed[2]) if parsed else {}


def spans_of(tree: pack.Tree, path: str, before: dict[str, set[str]]) -> tuple[list[str], list[Span], set[int]] | None:
    """The lines of a `NAMED` file, the spans of its names and the lines that are in no name's way. None where it can't be read.

    `before` is what its classes and dicts had in them, to tell a new field, method or row by.
    """
    text = tree.read([path]).get(path)
    # git ends no line at a lone `\r`, so line numbers would drift
    if text is None or re.search(r"\r(?!\n)", text):
        return None
    lines, skipped = re.split(r"\r?\n", text), set()
    if path.lower().endswith(".py"):
        if not (parsed := tree.python([path]).get(path)):
            return None
        spans, imports = python_spans(parsed[2], before)
        skipped = imports | python_comments(text)
    elif path.lower().endswith(SHELL):
        spans = [(at + 1, end + 1, name) for at, end, name in pack.script_functions(lines, tree)]
        skipped = {number for number, line in enumerate(lines, 1) if line.lstrip().startswith("#") or SOURCE.match(line)}
    else:
        spans = sections(lines)
    if lines[0].startswith("#!"):
        skipped.discard(1)
    return lines, spans, skipped


def planned_parts(work: Path, planned: list[str]) -> list[str]:
    """The planned list, with the bare path where a part's name is not in its file, or the file is shell that is not plain.

    A name the plan marks `NEW` keeps the mark where it would be new in a class or top-level dict. Else it counts as if it had none.
    """
    tree = pack.Tree(work, "HEAD", (), time.monotonic() + pack.SECONDS)
    names: dict[str, set[str]] = {}
    inside: dict[str, dict[str, set[str]]] = {}

    def held(entry: str) -> str:
        if not (found := NAMED_PART.fullmatch(entry)):
            return entry
        path, name = found[1], found[2].removesuffix(NEW)
        if path not in names:
            read = None if path.lower().endswith(SHELL) and not plain_shell(tree, path) else spans_of(tree, path, {})
            names[path] = {span[2] for span in read[1]} if read else set()
            inside[path] = python_names(tree, path) if read else {}
        if name != found[2] and is_new(name, inside[path]):
            return entry
        return unmarked(entry) if name in names[path] else path

    return [held(entry) for entry in planned]


def parts(tree: pack.Tree, path: str, ranges: list[tuple[int, int]], before: dict[str, set[str]]) -> set[str]:
    """The parts of a `NAMED` file the changed lines of one side fall in: `path#name`, or the bare path for a line in no name.

    A blank line is left out, and so is an import or a comment in no name. A `#!` first line is no comment. `before` is for `spans_of`.
    """
    if not (read := spans_of(tree, path, before)):
        return {path}
    lines, spans, skipped = read
    found = set()
    for first, count in ranges:
        for number in range(first, first + count):
            tree.in_time()
            if not lines[number - 1].strip():
                continue
            if names := names_at(spans, number):
                found |= {f"{path}#{name}" for name in names}
            elif number not in skipped:
                found.add(path)
    return found


def in_classes(tree: pack.Tree, path: str) -> dict[str, list[str]]:
    """The code of each method and class that sits straight in a class, by dotted name. A property and its setter share one."""
    found: dict[str, list[str]] = {}
    if parsed := tree.python([path]).get(path):
        for node, name, owner in pack.definitions(parsed[2]):
            if owner:
                found.setdefault(name, []).append(ast.dump(node))
    return found


def taken_from(old: pack.Tree, tip: pack.Tree, path: str, found: set[str]) -> set[str]:
    """The old methods and nested classes that differ though no part in `found` is in them, as where a new method takes the decorator of one."""
    after = in_classes(tip, path)
    differ = {f"{path}#{name}" for name, code in in_classes(old, path).items() if after.get(name) != code}
    return {part for part in differ if not any(_within(unmarked(one), part) for one in found)}


def changed(work: Path, base: str, ref: str = "HEAD") -> list[str]:
    """What the branch at `ref` changes since it left `base`, both sides of each file.

    A new, deleted or renamed file is its bare path. So is a submodule, and any file but Python, Markdown or shell. So is a shell file where the old or new text is not plain.
    """
    deadline = time.monotonic() + pack.SECONDS
    tip = pack.Tree(work, ref, (), deadline)
    old = pack.Tree(work, tip.git("merge-base", f"origin/{base}", ref).strip(), (), deadline)
    said = tip.git("diff", "--raw", "-z", "-M", "--no-ext-diff", old.tree, tip.tree).split("\0")[:-1]
    found: set[str] = set()
    at = 0
    while at < len(said):
        head, path = said[at].split(), said[at + 1]
        status = head[-1][0]
        at += 2
        if status in "RC":
            found |= {path, said[at]}
            at += 1
        elif status != "M" or "160000" in head[1] or not path.lower().endswith(NAMED):
            found.add(path)
        elif path.lower().endswith(SHELL) and not all(plain_shell(tree, path) for tree in (old, tip)):
            found.add(path)
        else:
            diff = tip.git("diff", "-U0", "--no-ext-diff", "--no-textconv", f"{old.tree}:{path}", f"{tip.tree}:{path}")
            if not pack.HUNK.search(diff):
                found.add(path)
            here: set[str] = set()
            for tree, ranges, before in zip((old, tip), pack.changed_lines(diff), ({}, python_names(old, path))):
                here |= parts(tree, path, ranges, before)
            if any(part != unmarked(part) for part in here):
                here |= taken_from(old, tip, path, here)
            found |= here
    return sorted(found)


def pr_opened(engine: Any, run: Run, work: Path) -> None:
    """Only a measure, so a failure never stops the PR."""
    if not delivers(run):
        return
    try:
        planned, found = (list(dict.fromkeys(map(unmarked, entries))) for entries in (files_of(engine.store, run), engine.tools.changed_parts(work, run.base)))
    except Exception as failed:  # `ast` raises MemoryError on a long enough file
        engine.store.event(run, "check_failed", reason=f"plan check: {failed!r}")
        return
    missed = [part for part in found if not any(_within(part, plan) for plan in planned)]
    unused = [plan for plan in planned if not any(_within(part, plan) for part in found)]
    engine.store.event(run, "plan_checked", planned=planned, changed=found, missed=missed, unused=unused, until=engine.overlap_waits_for(run))


def files(entries: list[str]) -> set[str]:
    return {bare(entry) for entry in entries}


def merged_at(event: dict[str, Any]) -> float:
    return event.get("merged_at") or stamp(event["at"])


def clashes(events: list[dict[str, Any]]) -> dict[str, int]:
    """Counts of PRs that needed a conflict fix the hold did not prevent, as plan_check.md defines them."""
    if not any(e["type"] == "plan_checked" for e in events):
        return {"total": 0, "wrong_list": 0}
    checked: dict[tuple[str, str], dict[str, Any]] = {}
    numbered: dict[tuple[str, str], tuple[str, str]] = {}
    started: dict[tuple[str, str], float] = {}
    merged: dict[tuple[str, str], float] = {}
    fixed: dict[tuple[str, str], float] = {}
    for e in events:
        run = e["repo"], e["key"]
        if e["type"] == "plan_checked":
            checked[run] = e
        elif e["type"] == "claimed":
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
            "until": Field("`pr` or `merge`, the repo's `overlap_waits_for`", mark=NAME),
        },
    )
}
