"""What the builder's report, the task list and the diff of its tests say about proof. Parsing only: no files, no git."""

import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

from .review import finding_blocks, findings, section
from .shadow import is_test

STATUSES = ("pass", "fail", "unverified")
NOTHING = {"", "-", "–", "—", "n/a", "none"}  # evidence that is none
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
# What `unittest` and `pytest` print for a test they can't find or import. Anything else counts as a test that ran.
UNITTEST_SUMMARY = re.compile(r"FAILED \(errors=(\d+)(?:, skipped=\d+)?\)")
UNITTEST_UNLOADED = re.compile(r"^ERROR: .+ \(unittest\.loader\._FailedTest\b", re.MULTILINE)
PYTEST_SUMMARY = re.compile(r"(?:=+ )?(?:no tests ran|\d+ (?:errors?|warnings?)(?:, \d+ (?:errors?|warnings?))*) in [\d.]+s.*")
PYTEST_UNFOUND = re.compile(r"^(?:ERROR: (?:file or directory not found|not found|found no collectors)\b|ImportError while importing test module )", re.MULTILINE)

PYTEST_AFTER = re.compile(r"$|ERROR: (?:file or directory not found|not found|found no collectors)\b|\(no match in any of ")
# How `script` in tools.py ends a `test` list that failed.
FAILED_STEPS = re.compile(r"^Failed:(?:\n  .+ \(exit \d+\))+\s*\Z", re.MULTILINE)
FAILED_STEP = re.compile(r"^  (.+) \(exit \d+\)$", re.MULTILINE)


def table(text: str, heading: str, columns: list[str]) -> list[tuple[str, list[str]]] | None:
    """The rows under this heading's table with these columns: each line as written, and its cells. None where there's no such table."""
    lines = [line.strip() for line in section(text, heading) if line.strip().startswith("|")]
    cells = [[cell.strip() for cell in CELL.split(line.removeprefix("|").removesuffix("|"))] for line in lines]
    head = next((n for n, row in enumerate(cells) if [cell.strip("*").lower() for cell in row] == columns), None)
    if head is None:
        return None
    return [(line, row) for line, row in zip(lines[head + 1:], cells[head + 1:]) if not all(re.fullmatch(r":?-+:?", cell) for cell in row)]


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


def name_not_found(log: str) -> bool:
    """Whether a failed run's output says only that the named test couldn't be found or imported. For a `test` list, each command that failed has to say so."""
    if not (listed := FAILED_STEPS.search(log)):
        return _unfound(log)
    failed = set(FAILED_STEP.findall(listed[0]))
    parts = re.split(r"^\$ (.*)\n", log[:listed.start() + 1], flags=re.MULTILINE)
    said = [output for command, output in zip(parts[1::2], parts[2::2]) if command in failed]
    return bool(said) and all(map(_unfound, said))


def _unfound(log: str) -> bool:
    """One runner's output. Its summary has to be the last line, bar the errors `pytest` prints after it."""
    lines = log.rstrip().splitlines()
    while lines and PYTEST_AFTER.match(lines[-1]):
        lines.pop()
    last = lines[-1] if lines else ""
    if summary := UNITTEST_SUMMARY.fullmatch(last):
        return int(summary[1]) == len(UNITTEST_UNLOADED.findall(log))
    return bool(PYTEST_SUMMARY.fullmatch(last) and PYTEST_UNFOUND.search(log))


def finding_tests(text: str) -> dict[str, tuple[str, list[str]]]:
    """The test each blocking finding names, by id, in the same two lines. Other kinds hand none on."""
    blocks_of = finding_blocks(text)
    return {finding["id"]: found for finding in findings(text) or [] if finding["kind"] == "blocking" and (found := _named_test(blocks_of[finding["id"]].splitlines()))}


def disputed(text: str) -> set[str]:
    """The ids of the findings listed under `## Disputed`."""
    return {match[1].upper() for line in section(text, "disputed") if (match := re.match(r"^[-*\s]*(F\d+)\b", line, re.IGNORECASE))}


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
