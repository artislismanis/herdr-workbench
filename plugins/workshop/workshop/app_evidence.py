"""The evidence step: the criteria it checks in the app, what its report says of each, and the route that gives. Reading only, no engine."""

import re
from pathlib import Path

from .hidden import done_lines, file_in
from .proof import criteria, table
from .review import section

STEP = "evidence"
CAPTURES = "captures"  # in the run's folder, so never in the worktree or git
COLUMNS = ["#", "criterion", "status", "capture", "what was seen"]
NOT_VISIBLE = "not visible in the app"
STATUSES = {"shown": "PASS", "notshown": "NOT_SHOWN", "couldntrun": "COULD_NOT_RUN", "couldnotrun": "COULD_NOT_RUN"}
NO_VISIBLE_PART = re.compile(r"^[-*\s]*\**Visible in the app\**\s*:\**\s*no\b", re.IGNORECASE | re.MULTILINE)
PAGE_IMAGE = re.compile(r"\.(page-\d+|rows)\.png$")  # an image of a page, or of the first rows, of a file the app produced, named after that file
SCREEN_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm"}
LOCKFILES = {"package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb", "uv.lock", "poetry.lock", "Pipfile.lock", "pylock.toml", "requirements.txt", "Cargo.lock", "Gemfile.lock", "composer.lock", "go.sum"}


def wanted(tasks: str, built: str) -> list[str]:
    """The criteria to check: the plan's done lines, or the builder's rows where the plan has none."""
    return done_lines(tasks) or [row["criterion"] or row["line"] for row in criteria(built) or []]


def no_visible_part(tasks: str) -> bool:
    """Whether the task list says `Visible in the app: no`. A missing line says nothing, so it isn't no."""
    return bool(NO_VISIBLE_PART.search(tasks))


def lockfiles(paths: list[str]) -> list[str]:
    """The lockfiles among what git status names, at any depth. A rename names both."""
    return [path for found in paths for path in found.split(" -> ") if Path(path.strip('"')).name in LOCKFILES]


def _rows(report: str) -> list[dict[str, str]] | None:
    found = table(report, "criteria", COLUMNS)
    if found is None:
        return None
    rows = []
    for line, cells in found:
        number, _, status, capture = [*cells, "", "", "", ""][:4]
        rows.append({"line": line, "number": number.strip("*`#. "), "status": re.sub(r"[^a-z]", "", status.lower()), "capture": capture})
    return rows


def nothing_shown(report: str) -> bool:
    """Whether the report has no rows at all. Ask only of one with no problems, where that means every criterion is listed as not visible."""
    return not _rows(report)


def not_visible(report: str) -> list[int]:
    """The numbers of the criteria listed as having nothing to see in the app."""
    return [int(match[1]) for line in section(report, NOT_VISIBLE) if (match := re.match(r"[-*]\s+\**#?(\d+)\b", line))]


def problems(report: str, count: int, captures: Path) -> list[str]:
    """What's wrong with the report, each as a line for its agent."""
    rows = _rows(report)
    if rows is None:
        return ["`## Criteria` has no table with the columns `| # | Criterion | Status | Capture | What was seen |`."]
    found, listed = [], set(not_visible(report))
    seen = set(listed)
    for row in rows:
        number = int(row["number"]) if row["number"].isdecimal() else 0
        if not 1 <= number <= count:
            found.append(f"This row's # isn't a criterion's number: {row['line']}")
            continue
        seen.add(number)
        if number in listed:
            found.append(f"Criterion {number} has a row and is also listed as not visible in the app.")
        if row["status"] not in STATUSES:
            found.append(f"Criterion {number}: the status isn't shown, not shown or couldn't run.")
        elif row["status"] == "shown":
            names = [name.strip(" `") for name in row["capture"].split(",") if name.strip(" `")]
            if not names:
                found.append(f"Criterion {number} is shown and names no capture.")
            found += [f"Criterion {number}: `{name}` isn't a file with anything in it under `{captures}`." for name in names if not (file_in(captures, name) and (captures / name).stat().st_size)]
    found += [f"Criterion {number} has no row and isn't listed as not visible in the app." for number in range(1, count + 1) if number not in seen]
    return found


def route(report: str) -> str:
    """The verdict the rows give. Couldn't run beats not shown, as a person has to step in anyway."""
    said = {STATUSES.get(row["status"]) for row in _rows(report) or []}
    return next((verdict for verdict in ("COULD_NOT_RUN", "NOT_SHOWN") if verdict in said), "PASS")


def tally(captures: Path) -> str:
    """How many captures, with the files the app produced and their page images counted apart from screenshots."""
    names = [path.name for path in captures.rglob("*") if path.is_file()]
    pages = sum(bool(PAGE_IMAGE.search(name)) for name in names)
    files = sum(Path(name).suffix.lower() not in SCREEN_TYPES for name in names)
    if not (files or pages):
        return str(len(names))
    counts = ((len(names) - files - pages, "screenshot"), (files, "file"), (pages, "page image"))
    said = [f"{n} {what}{'s' * (n != 1)}" for n, what in counts]
    return f"{said[0]}, {said[1]} and {said[2]}"
