"""What the builder's report, the task list and the diff of its tests say about proof. Parsing only: no files, no git."""

import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

from .review import section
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
BEFORE_REGEX = re.compile(r"(^|[(,=:\[!&|?{;]|=>|(?<![\w$.])(return|typeof|void|delete|in|instanceof|new|throw|case|do|else|default))\s*$")  # where a / starts a regex, and doesn't divide
BEFORE_MAYBE_REGEX = re.compile(r"(?<![\w$.])(of|await|yield)\s*$")  # these can be names too, so `of / 2` divides
HEAD = re.compile(r"(?<![\w$.])(if|for|for\s+await|while|with)\s*$")  # a statement follows its ), so a / there starts a regex
REGEX = re.compile(r"/(?!\*)(?:\\.|\[(?:\\.|[^\\\]])*\]|[^\\/\[])+/")


def criteria(text: str) -> list[dict[str, str]] | None:
    """The rows under `## Acceptance criteria`: each one's criterion, status, evidence and the line as written. None where there's no table."""
    lines = [line.strip() for line in section(text, "acceptance criteria") if line.strip().startswith("|")]
    cells = [[cell.strip() for cell in CELL.split(line.removeprefix("|").removesuffix("|"))] for line in lines]
    head = next((n for n, row in enumerate(cells) if [cell.strip("*").lower() for cell in row] == ["criterion", "status", "evidence"]), None)
    if head is None:
        return None
    rows = []
    for line, row in zip(lines[head + 1:], cells[head + 1:]):
        if all(re.fullmatch(r":?-+:?", cell) for cell in row):
            continue
        criterion, status, *evidence = [*row, "", ""][: max(3, len(row))]
        found = "|".join(evidence).strip().strip("|").strip()
        rows.append({"criterion": criterion, "status": status.strip("*`").strip().lower(), "evidence": "" if found.lower() in NOTHING else found, "line": line})
    return rows


def regression(text: str) -> tuple[str, list[str]] | None:
    """The test and the files to lay over the base, from `## Regression test`. None unless both are there."""
    said = {}
    for line in section(text, "regression test"):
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
    parens, head_end = [], None  # whether each open ( is a head's, and where in `blanked` the last head closed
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
        elif suffix in JS_LIKE and (regex := REGEX.match(rest)) and (BEFORE_REGEX.search(blanked) or len(blanked.rstrip()) == head_end or BEFORE_MAYBE_REGEX.search(blanked) and not rest[1].isspace()):  # its quotes open no string
            blanked, kept, at = blanked + regex[0], kept + regex[0], at + len(regex[0])
        elif suffix in HASH_COMMENTS and rest[0] == "#" and (suffix not in SHELL_LIKE or not at or line[at - 1].isspace()):
            break
        else:
            if rest[0] == "(":
                parens.append(bool(HEAD.search(blanked)))
            elif rest[0] == ")" and parens and parens.pop():
                head_end = len(blanked) + 1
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
