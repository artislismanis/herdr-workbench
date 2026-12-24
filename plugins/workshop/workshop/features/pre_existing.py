"""Workshop checks with `git blame` the lines of each finding a reviewer calls `pre-existing`: pre_existing.md."""

import re
from pathlib import Path
from typing import Any

from .. import findings as ledger
from ..engine import Engine
from ..engine_base import STOPS
from ..events import ID, Event, Field
from ..review import as_kind, finding_blocks, findings
from ..store import Run

SPAN = r"\d+(?:[-–]\d+)?(?![\w%]|[.–-]\d)"
JOIN = r"(?: *[,;] *(?:and +)?| +and +)"
LINES = rf"{SPAN}(?:{JOIN}{SPAN})*"
SURE = rf"{SPAN}(?:(?:{JOIN}{SPAN})+(?! +(?!and +`?[^\s`]*:\d)[\w`*]))?"  # not each number in a list, as the last can be a count: pre_existing.md
IN_BODY = re.compile(rf"(?P<other>\b[Ll]ines? {LINES} (?:of|in)\b)|`[^`\n]+:{LINES}`|\b[Ll]ines {LINES}|(?:{ledger.NAMED.pattern.removesuffix(r'\d+')}|(?<![^\s`(]):|\b[Ll]ine ){SURE}(?P<doubt>(?:{JOIN}| to ){SPAN})?")
RANGE = re.compile(r"((?<![^\s`(])([^\s`(]*):\d+)`?(?: to |[-–])`?\2?:(?=\d)|(\b[Ll]ines \d+) to (?=\d)")
FILE = re.compile(r"(?<![\w.@+/-])[\w.@+/-]*\w\.[a-z]\w*")
BETWEEN = re.compile(rf"(?<=[\d`]){JOIN}")
PLACE = re.compile(r"(.+?):(\d+)(?:[-–](\d+))?")
OLD, TOUCHED, UNCHECKED = "old", "touched", "unchecked"


def places(finding: dict[str, str], block: str) -> list[str]:
    """What the heading gives as its place, or else each line in the text, with its file. One that can be a count comes as written, which no look can read: pre_existing.md."""
    text = RANGE.sub(lambda at: f"{at[1] or at[3]}-", finding["location"] or block)
    if finding["location"]:
        return _with_files(text, "")[0]
    named, path, end = [], "", 0
    for match in IN_BODY.finditer(text):
        since = FILE.findall(re.split(r"\.\s|\n", text[end : match.start()])[-1])
        path, end = since[-1] if since else path, match.end()
        if match["other"]:
            named.append(match[0])
            continue
        doubt = match["doubt"] or ""
        found, path = _with_files(re.sub(r"^[Ll]ines? ", "", match[0].removesuffix(doubt)), path)
        named += [*found, doubt] if doubt else found
    return named


def _with_files(text: str, path: str) -> tuple[list[str], str]:
    """Each place in a list, where a line alone takes the file before it, and the last file."""
    named = []
    for part in (part.strip(" `") for part in BETWEEN.split(text)):
        if at := PLACE.fullmatch(part):
            path = at[1]
        named.append(f"{path}:{part.removeprefix(':')}" if path and re.fullmatch(f":?{SPAN}", part) else part)
    return named, path


def checked(engine: Engine, run: Run, step: dict[str, Any], text: str, saved: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """The report with each `pre-existing` finding on a line the branch changed as `blocking`, and the answers not yet in `saved`. One turned stays so for the round, whatever the reviewer writes over it."""
    old = [] if run.reviewing else [f for f in findings(text) or [] if f["kind"] == "pre-existing"]
    blocks, why, new = finding_blocks(text), {}, []
    held = turned(saved)
    known = {(d["id"], d["summary"], d["lines"]) for d in saved if "lines" in d}
    for finding in old:
        if said := held.get((finding["id"], finding["summary"])):
            why[finding["id"]] = said
            continue
        lines, touched, failed = _look(engine, run, places(finding, blocks[finding["id"]]))
        if touched:
            why[finding["id"]] = f"Workshop turned this from `pre-existing` into `blocking`, as the branch changed {', '.join(f'`{place}`' for place in touched)}."
        if (finding["id"], finding["summary"], lines) not in known:
            new.append({"id": finding["id"], "summary": finding["summary"], "lines": lines, "said": why.get(finding["id"], ""), "failed": failed})
    return as_kind(text, why, "pre-existing", "blocking") if why else text, new


def _look(engine: Engine, run: Run, named: list[str]) -> tuple[str, list[str], str]:
    """Whether the lines are old, touched or not checked, the first touched line of each place, and why a look failed."""
    work, touched, failed, unread = Path(run.worktree), [], "", not named
    for place in named:
        changed = None
        if at := PLACE.fullmatch(place):
            try:
                changed = engine.tools.blamed(work, engine._judged_from(run), at[1], int(at[2]), int(at[3] or at[2]))
            except STOPS as broke:
                failed = str(broke)
        if changed:
            touched.append(f"{at[1]}:{changed[0]}")
        unread = unread or changed is None
    return TOUCHED if touched else UNCHECKED if unread else OLD, touched, failed


def log(engine: Engine, run: Run, step: dict[str, Any], new: list[dict[str, Any]]) -> None:
    engine.store.event(run, "blamed", step=step["id"], **{lines: [d["id"] for d in new if d["lines"] == lines] for lines in (OLD, TOUCHED, UNCHECKED)})
    for reason in dict.fromkeys(d["failed"] for d in new if d["failed"]):
        engine.store.event(run, "check_failed", reason=f"pre-existing finding: {reason}")


def turned(saved: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    """What workshop said of each finding it made `blocking` this round, by id and summary."""
    return {(d["id"], d["summary"]): d["said"] for d in saved if d.get("lines") == TOUCHED}


def handover(engine: Engine, run: Run, events: list[dict[str, Any]]) -> list[str]:
    """A line for each finding still `pre-existing` on the reviewer's word alone."""
    last: dict[tuple[str, str], str] = {}
    for event in events:
        if event["type"] == "claimed":
            last = {}
        elif event["type"] == "blamed":
            last |= {(event["step"], id): lines for lines in (OLD, TOUCHED, UNCHECKED) for id in event[lines]}
    if UNCHECKED not in last.values():
        return []
    known = ledger.load(engine.store.files(run) / ledger.FILE).values()
    return [f"{e['step']} {e['id']} pre-existing, but workshop could not check its lines: {e['summary']}" for e in known if e["kind"] == "pre-existing" and e["outcome"] in ("", "open") and last.get((e["step"], e["id"])) == UNCHECKED]


EVENTS = {
    "blamed": Event(
        "2026-12-24",
        "Workshop checked with `git blame` the lines of the findings a review calls `pre-existing`. Once a finding and answer in each round.",
        {
            "step": Field("the step's id", mark=ID),
            OLD: Field("the ids whose lines all predate the branch", mark=ID),
            TOUCHED: Field("the ids on a line the branch changed, which became `blocking`", mark=ID),
            UNCHECKED: Field("the ids whose lines workshop couldn't check, which keep their kind", mark=ID),
        },
    )
}
