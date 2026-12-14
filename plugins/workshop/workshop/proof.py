"""What the builder's report, the task list and the diff of its tests say about proof. Parsing only: no files, no git."""

import re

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
    "retry": re.compile(r"\bmark\.flaky\b|^\s*@(flaky|retry)\b|--reruns\b|\bretryTimes\(|\bthis\.retries\(|\bretries[\"']?\s*:\s*[1-9]"),
    "sleep": re.compile(r"\b(time|asyncio|trio|Thread)\.sleep\(|(?<![.\w])sleep\(\s*[\d.]|\btime\.Sleep\(|^\s*sleep\s+\.?\d|\bwaitForTimeout\("),
}
BATS_SKIP = re.compile(r"^\s*skip(\s|$)")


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


def weakenings(diff: str) -> list[tuple[str, str]]:
    """Each skip, xfail, retry or sleep that a `-U0` diff adds to a test file: `path: line`, which a pass is remembered by, and the problem for the builder."""
    found, path, header = [], "", True
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            path, header = "", True
        elif header and line.startswith("+++ "):
            path = line[4:].rstrip("\t\r").strip('"').removeprefix("b/")
        elif line.startswith("@@"):
            header = False
        elif not header and line.startswith("+") and is_test(path):
            added = line[1:].strip()
            kind = next((kind for kind, pattern in WEAKENINGS.items() if pattern.search(added)), "")
            if not kind and path.endswith(".bats") and BATS_SKIP.match(added):
                kind = "skip"
            if kind:
                found.append((f"{path}: {added}", f"{path}: {kind} added to an existing test: `{added}`"))
    return found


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
