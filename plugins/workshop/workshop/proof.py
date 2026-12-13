"""What the builder's report and the task list say about proof. Parsing only: no files, no git."""

import re

from .review import section

STATUSES = ("pass", "fail", "unverified")
NOTHING = {"", "-", "–", "—", "n/a", "none"}  # evidence that is none
CELL = re.compile(r"(?<!\\)\|")  # an escaped pipe belongs to its cell
BUG = re.compile(r"^[-*\s]*\**Bug\**\s*:\**\s*yes\b", re.IGNORECASE | re.MULTILINE)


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
