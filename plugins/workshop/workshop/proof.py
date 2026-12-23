"""What the builder's report, the task list and the diff of its tests say about proof. Parsing only: no files, no git."""

import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .review import finding_blocks, findings, section
from .shadow import is_test

STATUSES = ("pass", "fail", "unverified")
NOTHING = {"", "-", "–", "—", "n/a", "none"}  # evidence that is none
COUNTED = {"criterion", "status"}  # a table with either column holds criteria
CELL = re.compile(r"(?<!\\)\|")  # an escaped pipe belongs to its cell
BUG = re.compile(r"^[-*\s]*\**Bug\**\s*:\**\s*yes\b", re.IGNORECASE | re.MULTILINE)
# Ways to get a test past without fixing anything. Calls, decorators and raises only, as tests often say "skip" or "retry".
WEAKENINGS = {
    "skip": re.compile(r"^\s*@(unittest\.)?skip|\bmark\.skip|\braise\s+(unittest\.)?SkipTest\b|\bpytest\.importorskip\(|\bpytest\.skip\(|\bself\.skipTest\(|\b(it|test|describe)\.skip\b\s*[.(`]|\b(xit|xdescribe|xtest)\(|\bt\.Skip(Now|f)?\("),
    "xfail": re.compile(r"\bpytest\.xfail\(|\bmark\.xfail\b|^\s*@(xfail|(unittest\.)?expectedFailure)\b|\b(it|test)\.failing\(|\btest\.fails\("),
    "retry": re.compile(r"\bmark\.flaky\b|^\s*@(flaky|retry)\b|\bretryTimes\(|\bthis\.retries\(|\bretries\s*:\s*[1-9]"),
    "sleep": re.compile(r"\b(time|asyncio|trio|Thread)\.sleep\(|(?<![.\w])sleep\(\s*[\d.]|\btime\.Sleep\(|^\s*sleep\s+\.?\d|\bwaitForTimeout\("),
}
BATS_SKIP = re.compile(r"^\s*skip(\s|$)")
RETRY_VALUES = re.compile(r"""--reruns\b|["']retries["']\s*:\s*[1-9]""")  # config values, which live in strings
HASH_COMMENTS = {".py", ".sh", ".bash", ".bats", ".rb", ".yml", ".yaml", ".toml", ".cfg", ".ini"}
SHELL_LIKE = {".sh", ".bash", ".bats", ".yml", ".yaml"}  # where a # inside a word, as in $#, is no comment
SLASH_COMMENTS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".java", ".kt", ".rs", ".swift", ".c", ".cc", ".cpp", ".cs", ".scala", ".dart", ".php"}
QUOTES = "'\"`"
JS_LIKE = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
DOC_LINE = re.compile(r"\*(\s|/|$)")  # not `*p = 1`, which is code


def table(text: str, heading: str, columns: list[str]) -> list[tuple[str, list[str]]] | None:
    """The rows under this heading: each line as written, and its cells by `columns`, then any past its header. None where no header is `columns` exactly.

    A row counts unless the header of its table has neither `COUNTED` column. A line with both is a header, and so is a first line with a rule below it that fails `_has_status`.
    """
    lines = [line.strip() for line in section(text, heading, blanks=True)]
    cells = [[cell.strip() for cell in CELL.split(line.removeprefix("|").removesuffix("|"))] if line.startswith("|") else [] for line in lines]
    rows: list[tuple[str, list[str]]] = []
    header, above = columns, []
    found = another = False
    for line, row, below in zip(lines, cells, [*cells[1:], []]):
        names = [cell.strip("*`: ").lower() for cell in row]
        if not row:
            another = False
        elif COUNTED <= set(names) or (not above and _rule(below) and not any(_has_status(row, of.index("status")) for of in (columns, header) if "status" in of)):
            another = COUNTED.isdisjoint(names)
            header = header if another else names
            found = found or names == columns
        elif not another and not _rule(row):
            named = dict(zip(reversed(header), reversed([*row, *[""] * len(header)][: len(header)])))
            rows.append((line, [*(named.get(name, "") for name in columns), *row[len(header):]]))
        above = row
    return rows if found else None


def _rule(row: list[str]) -> bool:
    """Whether this is the line of dashes under a header."""
    return bool(row) and all(re.fullmatch(r":?-+:?", cell) for cell in row)


def _has_status(row: list[str], at: int) -> bool:
    """Whether the row says one status, or its cell at `at` is empty or `fail`. A header such as `| Suite | Pass | Fail |` does neither."""
    said = [cell.strip("*` ").lower() for cell in row]
    return said[at:at + 1] in ([""], ["fail"]) or sum(cell in STATUSES for cell in said) == 1


def criteria(text: str) -> list[dict[str, str]] | None:
    """The rows under `## Acceptance criteria`: each one's criterion, status, evidence and the line as written. None where there's no table."""
    found_rows = table(text, "acceptance criteria", ["criterion", "status", "evidence"])
    if found_rows is None:
        return None
    rows = []
    for line, row in found_rows:
        criterion, status, *evidence = [*row, "", ""][: max(3, len(row))]
        found = "|".join(evidence).strip().strip("|").strip()
        rows.append({"criterion": criterion, "status": status.strip("*`").strip().lower(), "evidence": "" if found.lower() in NOTHING else found, "line": line})
    return rows


def regression(text: str) -> tuple[str, list[str]] | None:
    """The test and the files to lay over the base, from `## Regression test`. None unless both are there."""
    return _named_test(section(text, "regression test"))


def finding_tests(text: str) -> dict[str, tuple[str, list[str]]]:
    """The test each blocking finding names, by id, in the same two lines. Other kinds hand none on."""
    blocks_of = finding_blocks(text)
    return {finding["id"]: found for finding in findings(text) or [] if finding["kind"] == "blocking" and (found := _named_test(blocks_of[finding["id"]].splitlines()))}


def from_another(steps: list[dict[str, Any]], mine: str) -> re.Pattern[str] | None:
    """Matches a disputed bullet that names a step other than `mine`, as each reviewer numbers its own findings."""
    others = "|".join(re.escape(s["id"]) for s in steps if s["id"] != mine)
    return re.compile(rf"[-*\s]*F\d+ +from +`?(?:{others})(?![\w-])", re.IGNORECASE) if others else None


def disputed(text: str, steps: list[dict[str, Any]]) -> set[str]:
    """The ids of the findings of `ai-review`, which writes the tests, listed under `## Disputed`."""
    theirs = from_another(steps, "ai-review")
    return {match[1].upper() for line in section(text, "disputed") if not (theirs and theirs.match(line)) and (match := re.match(r"^[-*\s]*(F\d+)\b", line, re.IGNORECASE))}


def _named_test(lines: list[str]) -> tuple[str, list[str]] | None:
    said = {}
    for line in lines:
        if match := re.match(r"^[-*\s]*\**(Test|Files)\**\s*:\**\s*(.+?)\s*$", line):
            said[match[1]] = match[2]
    test = said.get("Test", "").strip("`")
    files = [name.strip().strip("`").removeprefix("./") for name in said.get("Files", "").split(",")]
    files = [name for name in files if name]
    return (test, files) if test and files else None


def bug_flag(tasks: str) -> bool:
    """Whether the task list says `Bug: yes`."""
    return bool(BUG.search(tasks))


def _code(line: str, path: str) -> tuple[str, str]:
    """An added line without its comments: once with what its strings hold blanked, once with it kept."""
    suffix = Path(path).suffix.lower()
    slashes = suffix in SLASH_COMMENTS
    if slashes and DOC_LINE.match(line):  # inside a block comment, up to where it closes
        line = line.partition("*/")[2].strip()
    blanked, kept, at = "", "", 0
    while at < len(line):
        rest = line[at:]
        if rest[0] in QUOTES:
            string = re.match(rf"{rest[0]}(?:\\.|[^\\{rest[0]}])*{rest[0]}", rest)
            if not string:  # one that never closes leaves the rest as code, so it still counts
                return blanked + rest, kept + rest
            blanked, kept, at = blanked + rest[0] * 2, kept + string[0], at + len(string[0])
        elif slashes and rest.startswith("/*") and "*/" in rest[2:]:
            blanked, kept, at = blanked + " ", kept + " ", at + rest.index("*/", 2) + 2
        elif slashes and rest.startswith("//"):
            break
        elif suffix in JS_LIKE and rest[0] == "/" and not rest.startswith("/*"):  # a regex or a divide: don't guess, count the rest
            return blanked + rest, kept + rest
        elif suffix in HASH_COMMENTS and rest[0] == "#" and (suffix not in SHELL_LIKE or not at or line[at - 1].isspace()):
            break
        else:
            blanked, kept, at = blanked + rest[0], kept + rest[0], at + 1
    return blanked.strip(), kept.strip()


def _path(header: str) -> str:
    """The file a diff's `+++ ` line names."""
    return header[4:].rstrip("\t\r").strip('"').removeprefix("b/")


def _new_files(diff: str) -> set[str]:
    """The files the diff adds whole, as its old side hasn't got them."""
    found, new, header = set(), False, True
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            new, header = False, True
        elif header and line == "--- /dev/null":
            new = True
        elif header and new and line.startswith("+++ "):
            found.add(_path(line))
        elif line.startswith("@@"):
            header = False
    return found


def weakened(diff: str) -> Iterator[tuple[str, str, str]]:
    """The path, kind and line of each skip, xfail, retry or sleep that a `-U0` diff adds to a test file. Comments and what strings hold don't count."""
    path, header = "", True
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            path, header = "", True
        elif header and line.startswith("+++ "):
            path = _path(line)
        elif line.startswith("@@"):
            header = False
        elif not header and line.startswith("+") and is_test(path):
            added = line[1:].strip()
            code, with_strings = _code(added, path)
            kind = next((kind for kind, pattern in WEAKENINGS.items() if pattern.search(code)), "")
            if not kind and RETRY_VALUES.search(with_strings):
                kind = "retry"
            if not kind and path.endswith(".bats") and BATS_SKIP.match(code):
                kind = "skip"
            if kind:
                yield path, kind, added


def weakenings(diff: str) -> list[tuple[str, str]]:
    """Each weakened line as `path: line`, which a pass is remembered by, and the problem for the builder."""
    return [_said(*found) for found in weakened(diff)]


def resolved(ours: str, theirs: str) -> list[tuple[str, str]]:
    """The weakenings a conflict resolution adds itself, as `weakenings` gives them, from the diffs against each side with added files in.

    The merge brings in each side's own lines, so one counts only where both diffs add it. A file new to both is no existing test.
    """
    neither = _new_files(ours) & _new_files(theirs)
    both = Counter(weakened(ours)) & Counter(weakened(theirs))
    return [_said(path, kind, added) for path, kind, added in both.elements() if path not in neither]


def _said(path: str, kind: str, added: str) -> tuple[str, str]:
    return f"{path}: {added}", f"{path}: {kind} added to an existing test: `{added}`"


def table_problems(rows: list[dict[str, str]] | None) -> list[str]:
    """Why the table doesn't stand, each as a line for the builder."""
    if rows is None:
        return ["`## Acceptance criteria` has no table with the columns `| Criterion | Status | Evidence |`."]
    if not rows:
        return ["The acceptance criteria table has no rows."]
    found = []
    for row in rows:
        name = row["criterion"] or row["line"]
        if row["status"] not in STATUSES:
            found.append(f"{name}: the status is {row['status'] or 'empty'}, not pass, fail or unverified.")
        elif row["status"] == "fail":
            found.append(f"{name}: the row says fail.")
        elif row["status"] == "pass" and not row["evidence"]:
            found.append(f"{name}: a pass needs evidence.")
    return found


def form_problems(text: str) -> list[str]:
    """What's wrong with the table where only its form is. None where a row says fail, as that's a fault in the work."""
    rows = criteria(text)
    return [] if any(row["status"] == "fail" for row in rows or []) else table_problems(rows)
