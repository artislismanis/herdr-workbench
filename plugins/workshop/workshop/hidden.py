"""The hidden acceptance tests: where they're kept, the deny rules that keep other agents from them, and what their manifest must hold."""

import hashlib
import json
import os
import re
import shutil
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from .review import HEADING, fenced

STEP = "acceptance-tests"
FOLDER = "hidden-tests"  # in the run's folder, so never in git
MANIFEST = "manifest.json"
TREE = "tree"  # the test files, each at the path it takes in the worktree
EARLIER = "earlier"  # the finished sets before the newest, numbered from 1, inside `FOLDER` so its deny rules cover them
UNFINISHED = "unfinished"  # there while a writer's set isn't done
PLAN = "plan.md"  # the plan a finished set was written from
STOP_REASON = "stop-reason.md"  # each stop or question that was kept off the work item, in full
BEFORE = f"{FOLDER}/before-build"  # the repo before the branch's work, for a writer after a build. It may try tests there, so the deny rules must cover it
# A file tool's rules don't bind the shell, and each part of a compound command is matched alone, so a full path would miss a relative one after `cd`.
BASH_RULE = f"Bash(*{FOLDER}*)"
BULLET = re.compile(r"(?:[-*+]|\d+[.)])\s+")
CELLS = r"(?<!\\)\|"
CODE_LINE = 20  # characters. A shorter line, such as an import, can be in a report by chance
SHORT_LINE = 8  # characters. For a reason from a model, which loses little where it's held back by chance


def in_pipeline(pipeline: dict[str, Any]) -> bool:
    return any(step["id"] == STEP for step in pipeline["steps"])


def deny_rules(folder: Path) -> list[str]:
    """Edit covers every tool that writes a file, so the tests can't be changed either. The Bash rule refuses any command that names the folder. `-*` covers a set a restart renamed `hidden-tests-<n>`."""
    return [*(f"{tool}(/{folder}{end}/**)" for tool in ("Read", "Edit") for end in ("", "-*")), BASH_RULE]


def is_rule(rule: str) -> bool:
    return rule == BASH_RULE or rule.endswith((f"/{FOLDER}/**)", f"/{FOLDER}-*/**)"))


def _rule(line: str) -> bool:
    """A table's `|---|` row."""
    return "-" in line and re.fullmatch(r"\|[|:\- \t]*", line) is not None


def _done(tasks: str) -> list[tuple[str, int, int]]:
    """Each done line, with its first line in the file and the one after its last. They are the top-level bullets under the task list's first `## Done…` or `## What done…` heading, each with the lines that carry it on. In a table, the first cell of each row under its header."""
    lines = tasks.splitlines()
    code = fenced(lines)  # a block left open runs to the end, so what's above it still counts
    marks = [(number, len(mark[1]), mark[2] or "") for number, line in enumerate(lines) if number not in code and (mark := HEADING.match(line))]
    start = next((number for number, level, words in marks if level == 2 and re.match(r"(?:what )?done\b", words, re.IGNORECASE)), None)
    if start is None:
        return []
    end = next((number for number, level, _ in marks if number > start and level <= 2), len(lines))
    body = ["" if number in code else lines[number] for number in range(start + 1, end)]
    found: list[tuple[str, int, int]] = []
    table = False  # past a table's `|---|` row. Blank lines are passed over, so only other text ends it
    for at, line in enumerate(body):
        if not line.strip():
            continue
        if line.startswith("|"):
            header = not (at and body[at - 1].startswith("|")) and any(_rule(below) for below in body[at + 1 : at + 2])
            if _rule(line):
                table = True
            elif table and not header and not re.fullmatch(r"[| \t]+", line):
                found.append((re.split(CELLS, line)[1].replace("\\|", "|").strip(), start + 1 + at, start + 2 + at))
            continue
        table = False
        if bullet := BULLET.match(line):
            found.append((line[bullet.end():].strip(), start + 1 + at, start + 2 + at))
        elif found and line[0].isspace():
            found[-1] = (f"{found[-1][0]} {line.strip()}", found[-1][1], start + 2 + at)
    return found


def done_lines(tasks: str) -> list[str]:
    return [text for text, _, _ in _done(tasks)]


def reworded(tasks: str, number: int, text: str) -> str:
    """The task list with one done line changed. A table's row keeps its other cells."""
    lines = tasks.splitlines(keepends=True)
    _, first, end = _done(tasks)[number - 1]
    if bullet := BULLET.match(lines[first]):
        lines[first:end] = [f"{bullet[0]}{text}\n"]
    else:
        cells = re.split(CELLS, lines[first])
        lines[first] = "|".join([cells[0], f" {text.replace('|', chr(92) + '|')} ", *cells[2:]])
    return "".join(lines)


def file_in(tree: Path, name: Any) -> bool:
    """Whether this names a file under the folder, by its path from there."""
    if not isinstance(name, str) or not name or PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts:
        return False
    path = tree / name
    return path.is_file() and path.resolve().is_relative_to(tree.resolve())  # a link out of the folder isn't one of its files


def earlier(folder: Path) -> list[Path]:
    """The kept sets, oldest first."""
    return sorted((path for path in (folder / EARLIER).glob("*") if path.name.isdigit()), key=lambda path: int(path.name))


def trees(folder: Path) -> list[Path]:
    """The test files of the newest set and of each kept one."""
    return [kept / TREE for kept in (folder, *earlier(folder))]


def set_aside(folder: Path) -> None:
    """Clears the way for new tests. A finished set moves under `earlier/`, and an unfinished one goes."""
    found = [path for name in (TREE, MANIFEST, PLAN) if (path := folder / name).exists()]
    if not found:
        return
    if (folder / UNFINISHED).exists():
        for path in found:
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        return
    kept = folder / EARLIER / str(1 + max((int(path.name) for path in earlier(folder)), default=0))
    kept.mkdir(parents=True)
    for path in found:
        path.rename(kept / path.name)


def put_back(folder: Path) -> None:
    """The newest kept set, in place of an unfinished one. Copied first, so a tick killed here does it again."""
    if not (kept := earlier(folder)):
        return
    set_aside(folder)
    shutil.copytree(kept[-1] / TREE, folder / TREE, symlinks=True, dirs_exist_ok=True)
    for name in (MANIFEST, PLAN):
        if (path := kept[-1] / name).exists():
            shutil.copyfile(path, folder / name)
    (folder / UNFINISHED).unlink()
    shutil.rmtree(kept[-1])


def begin(folder: Path) -> None:
    set_aside(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / UNFINISHED).touch()


def finish(folder: Path, tasks: str) -> None:
    if (folder / UNFINISHED).exists() and entries(folder) is not None:
        (folder / PLAN).write_text(tasks, encoding="utf-8")
        (folder / UNFINISHED).unlink(missing_ok=True)


def _by_line(folder: Path, tasks: str) -> dict[str, str] | None:
    """What tells each done line's test apart, or "" where it has none. Nothing where the set can't be used."""
    if (found := entries(folder)) is None:
        return None
    plan = folder / PLAN
    wanted = done_lines(plan.read_text(encoding="utf-8", errors="replace") if plan.exists() else tasks)
    return {wanted[n - 1]: line_key(folder, entry, wanted[n - 1]) if "test" in entry else "" for entry in found if (n := entry["line"]) <= len(wanted)}


def changes(folder: Path, tasks: str) -> list[str]:
    """What the newest rewrite did to each done line's test, a line each, with no code, path or id."""
    kept = earlier(folder)
    if not kept or (folder / UNFINISHED).exists() or (old := _by_line(kept[-1], tasks)) is None or (new := _by_line(folder, tasks)) is None:
        return []
    said = []
    for text in dict.fromkeys([*new, *old]):
        before, after = old.get(text, ""), new.get(text, "")
        if before or after:
            what = "added" if not before else "removed" if not after else "kept" if before == after else "changed"
            said.append(f"Hidden test {what}: {text}")
    return said


def moved(folder: Path, tasks: str, again: list[str]) -> list[str]:
    """A problem for each done line, not one of `again`, whose test isn't the last set's byte for byte."""
    if not (kept := earlier(folder)) or (old := _by_line(kept[-1], tasks)) is None or (new := _by_line(folder, tasks)) is None:
        return []
    return [
        f"Done line {number} isn't one to write again, so its entry and its files stay byte for byte as in `{kept[-1]}`: {text}"
        for number, text in enumerate(done_lines(tasks), 1)
        if text not in again and old.get(text, "") != new.get(text, "")
    ]


def public_text(tasks: str, work_item: str = "") -> str:
    """What the builder reads, so a test may quote it. `done_lines` has each wrapped done line whole."""
    return "\n".join([tasks, work_item, *done_lines(tasks)])


def code_lines(path: Path, public: str) -> list[str]:
    """The lines of a test file that tell it from other text: long enough not to match by chance, and not in what the builder reads."""
    return [code for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if len(code := line.strip()) >= CODE_LINE and code not in public]


def problems(folder: Path, tasks: str, report: str, work_item: str = "") -> list[str]:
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
            if file_in(tree, name):
                files.append(tree / name)
            else:
                found.append(f"Line {number}: {json.dumps(name)} isn't a file under `{tree}`, named by its path from the repo's root.")
    found += [f"Done line {n} has neither tests nor a reason: {text}" for n, text in enumerate(wanted, 1) if n not in seen]
    public = public_text(tasks, work_item)
    old = [path for kept in earlier(folder) for path in (kept / TREE).rglob("*") if path.is_file()]
    def quoted(path: Path) -> bool:
        return any(code in report for code in code_lines(path, public))

    ask = "The builder reads it, so take all test code out of it."
    found += [f"The report holds a line of `{path.relative_to(folder)}`. {ask}" for path in dict.fromkeys(files) if quoted(path)]
    if any(quoted(path) for path in old):
        found.append(f"The report holds test code from an earlier set. {ask}")  # this reaches the work item, so it names no path
    return found


def entries(folder: Path) -> list[dict[str, Any]] | None:
    """The manifest's entries, or nothing where it can't be used. Not held to the task list, so one rewritten since can't drop the tests."""
    if problems(folder, "", ""):
        return None
    return json.loads((folder / MANIFEST).read_text(encoding="utf-8"))["lines"]


def _strings(value: Any) -> Iterator[str]:
    """Every string in a manifest's entries but a reason, which is prose. A wrong key or shape still counts, as a fault prints it."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in (item for key, item in value.items() if key != "reason") if isinstance(value, dict) else value:
            yield from _strings(item)


def _names(folder: Path, entries: list[dict[str, Any]]) -> set[str]:
    """Each path and id of a hidden test, from the newest set, the kept ones and the run's own entries."""
    found = set(_strings(entries))
    for kept in (folder, *earlier(folder)):
        found.update(path.relative_to(kept / TREE).as_posix() for path in (kept / TREE).rglob("*") if path.is_file())
        try:
            found.update(_strings(json.loads((kept / MANIFEST).read_text(encoding="utf-8"))["lines"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass  # no manifest that can be read, so no names from it
    found |= {json.dumps(name)[1:-1] for name in found}  # as a printed entry spells it
    return {name for name in found if name.strip()}


def names_one(folder: Path, text: str, entries: list[dict[str, Any]]) -> bool:
    return any(name in text for name in _names(folder, entries))


def quotes(folder: Path, text: str, entries: list[dict[str, Any]], public: str) -> bool:
    """Whether this holds a line of a hidden test or of its output, a long piece of one, or a path, an id or a word of one. Spaces are evened out first."""
    names = _names(folder, entries)
    ends = {end for name in names for end in (name.rsplit("/", 1)[-1], name.rsplit("::", 1)[-1]) if len(end) >= SHORT_LINE}
    folders = {path.name for tree in trees(folder) for path in tree.rglob("*") if path.is_dir()}
    words = {word for name in names for word in re.findall(r"\w+", name) if len(word) >= SHORT_LINE} - folders - set(re.findall(r"\w+", public))
    if any(name in text for name in names | ends) or words & set(re.findall(r"\w+", text)):
        return True
    said, public = " ".join(text.split()), " ".join(public.split())
    pieces = {piece for at in range(len(said) - CODE_LINE + 1) if (piece := said[at : at + CODE_LINE]) not in public}
    files = [path for tree in trees(folder) for path in tree.rglob("*") if path.is_file()] + list((folder / "runs").glob("*.log"))
    for path in files:
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = " ".join(raw.split())
            if len(line) >= SHORT_LINE and line in said and line not in public or any(piece in line for piece in pieces):
                return True
    return False


def withhold(folder: Path, reason: str, entries: list[dict[str, Any]]) -> str:
    """A stop or question as the work item may have it, as the builder reads that. One that names a hidden test is added to a file the builder is refused."""
    if not names_one(folder, reason, entries):
        return reason
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / STOP_REASON).open("a", encoding="utf-8") as kept:
        kept.write(f"{reason}\n\n")
    return f"Workshop needs you. What it says names a hidden test, so it isn't here. It's in `{FOLDER}/{STOP_REASON}` in the run's folder."


def in_the_way(work: Path, paths: list[str], laid: list[str]) -> list[str]:
    """What stands where these tests go and wasn't put there by workshop, so copying them would write over it or out of the worktree."""
    found = set()
    for name in paths:
        path = work / name
        blocked = next((above for above in reversed(path.parents) if above.is_relative_to(work) and above != work and os.path.lexists(above) and not (above.is_dir() and above.resolve().is_relative_to(work.resolve()))), None)
        if blocked:
            found.add(blocked.relative_to(work).as_posix())
        elif os.path.lexists(path) and (name not in laid or path.is_dir() and not path.is_symlink()):
            found.add(name)
    return sorted(found)


def lay(folder: Path, work: Path, paths: list[str]) -> None:
    for name in paths:
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)  # or a link left there would be written through
        shutil.copyfile(folder / TREE / name, path)


def line_key(folder: Path, entry: dict[str, Any], text: str) -> str:
    """What makes a done line and its hidden test the same ones as before. The line's number is left out, as it can change."""
    files = [[name, hashlib.sha256((folder / TREE / name).read_bytes()).hexdigest()] for name in entry["files"]]
    return hashlib.sha256(json.dumps([text, entry["test"], files]).encode()).hexdigest()


def command_file(files: Path, phase: str, suffix: str) -> Path:
    """Where a proof run's log or exit code goes. A hidden test's are kept with the tests, as test output quotes their source."""
    return (files / FOLDER / "runs" if phase.startswith("proof-hidden-") else files) / f"{phase}.{suffix}"
