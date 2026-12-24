"""Places the fresh reviewer's notes on the diff, for a person to read in hunk."""

import json
import os
import re
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .findings import FINDING_CAUSES, UNKNOWN

AGENT_FILE_LIMIT = 1_000_000  # bytes, well past any real reply or PR description
RISK_LINE = re.compile(r"^[-*\s]*(Risk|Safe|Confidence):\*{0,2}\s*(.+?)[\s.*]*$")
SAFE = ("new tests", "docs", "logging", "refactor with no behaviour change", "dead code removal", "patch dependency bump")
HEADING = re.compile(r"^(#{1,6})(?:\s+(.*?))?\s*$")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
WHERE = r"\(([^()]*:\d+[^()]*)\)"  # the "(path:line)" a reviewer may put after the id
FINDING = re.compile(rf"^(F\d+) +(?:{WHERE} +)?(blocking|note|needs you|pre-existing): +(.+)$", re.IGNORECASE)
# The one bullet that counts: with its location first, it can only be meant as a finding.
BULLET = re.compile(rf"^[-*] +(F\d+) +{WHERE} +(blocking|note|needs you|pre-existing): +(.+)$", re.IGNORECASE)
# A line that reads as a finding, however it's marked up.
SHAPED = re.compile(r"^[\s>#*_`+\[(|-]*(?:\d+[.)][\s*_`\[]*)?F\d+\b[^A-Za-z0-9]*(?:\([^()]*:\d+[^()]*\)[^A-Za-z0-9]*)?(?:blocking|note|needs you|pre-existing)\b[*_` ]*(?:[:|)\]–—-]|$)", re.IGNORECASE)
# How a re-review says what became of a finding it closed.
ADDRESSED = re.compile(rf"^[-*] +(F\d+) +(?:{WHERE} +)?(fixed|withdrawn|disputed|accepted): *(.*)$", re.IGNORECASE)
KIND = re.compile(rf"^(\W*F\d+ +(?:{WHERE} +)?)(?:blocking|pre-existing)", re.IGNORECASE)  # up to the kind, and the kind, on the first line of a finding
TRIED = re.compile(r"^[-*\s]*\**Tried:\**\s*(.+)$")
TRACED = re.compile(r"^[-*+\s]*[*_`]*Traced to[*_`]*:(.*)$", re.IGNORECASE)
SMALL_FIX = re.compile(r"^[-*\s]*[*`]*Small fix:[*`]*\s*yes[*`.\s]*$", re.IGNORECASE)
VERDICT = re.compile(r"^VERDICT: ([A-Z_]+)\s*$", re.MULTILINE)
# A line that reads as a verdict, or as a blocking fault, however it's marked up.
VERDICT_SHAPED = re.compile(r"^[\s>#*_`+-]*VERDICT\b", re.IGNORECASE)
BLOCKING_SHAPED = re.compile(r"^[^A-Za-z0-9]*(?:\d+[.)][^A-Za-z0-9]*)?blocking\b", re.IGNORECASE)
BRIEF_LINE = re.compile(r"^(?:[-*\s]*|\S+ asks: )\**(Overview|What|Why|Background|Bottom line|Ask):\*{0,2}\s*(.+)$")


def verdicts(text: str) -> list[str]:
    """Every VERDICT line's word, in order. Most callers go by the last."""
    return VERDICT.findall(text)


def section(text: str, heading: str, *, blanks: bool = False) -> list[str]:
    """The lines under a report's heading, subheadings included, and with `blanks` the blank ones too."""
    lines = text.splitlines()
    code = fenced(lines)
    found: list[str] = []
    depth = 0
    for number, line in enumerate(lines):
        mark = None if number in code else HEADING.match(line)
        level = len(mark[1]) if mark else 0
        if level and not depth and (mark[2] or "").lower() == heading:
            depth = level
        elif level and depth and level <= depth:
            depth = 0
        elif depth and (blanks or line.strip()) and not line.startswith("VERDICT:"):
            found.append(line)
    return found


def proposed_places(text: str) -> list[str]:
    """The places a report's `## Where this goes` section lists, one a bullet."""
    return [line.strip()[2:].strip() for line in section(text, "where this goes") if line.strip()[:2] in ("- ", "* ", "+ ") and line.strip()[2:].strip()]


def risk_view(text: str) -> dict[str, Any] | None:
    """The reviewer's rating of a change it passed. It writes this by hand, so anything missing or odd means no rating. `safe` is empty when part of the change falls in no safe category."""
    given = verdicts(text)
    found = [match for line in section(text, "risk") if (match := RISK_LINE.match(line.replace("`", "").strip()))]
    said = {match[1]: match[2].lower() for match in found}
    if given[-1:] != ["PASS"] or len(found) != 3 or len(said) != 3:
        return None
    safe = [] if said["Safe"] == "no" else [part.strip() for part in said["Safe"].split(",")]
    if said["Risk"] not in ("low", "medium", "high") or set(safe) - set(SAFE) or not re.fullmatch(r"10|[1-9]", said["Confidence"]):
        return None
    return {"risk": said["Risk"], "safe": safe, "confidence": int(said["Confidence"])}


def fenced(lines: list[str]) -> dict[int, bool]:
    """The numbers of the lines in code blocks, each true while its block is still open."""
    found, fence = {}, ""
    for number, line in enumerate(lines):
        if (mark := FENCE.match(line)) and not (mark[1][0] == "`" and "`" in mark[2]):
            if not fence:
                fence = mark[1]
                found[number] = True
            elif mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
                found[number] = False
            else:
                found[number] = True
        elif fence:
            found[number] = True
    return found


def headings(lines: list[str]) -> list[tuple[int, int, str]] | None:
    """Each heading's line number, level and words. A `#` line in a code block isn't one, and a block left open means there's no telling."""
    code = fenced(lines)
    if code and code[max(code)]:
        return None
    return [(number, len(heading[1]), heading[2] or "") for number, line in enumerate(lines) if number not in code and (heading := HEADING.match(line))]


def _parsed(text: str) -> tuple[list[tuple[int, dict[str, str]]], int] | None:
    """Each finding under `## Findings` with the line it starts on, and the line the section ends before. None where they can't be told."""
    lines = text.splitlines()
    marks = headings(lines)
    starts = [number for number, level, words in marks or [] if level == 2 and words.lower() == "findings"]
    if marks is None or len(starts) != 1:
        return None
    # A `#` line doesn't end the section: it's likelier a comment left out of a code block, with findings after it.
    end = next((number for number, level, _ in marks if number > starts[0] and level == 2), len(lines))
    own = {number: FINDING.match(words) for number, level, words in marks if starts[0] < number < end and level == 3}
    code = fenced(lines)
    own |= {number: match for number in range(starts[0] + 1, end) if number not in code and (match := BULLET.match(lines[number]))}
    # A finding written some other way, or after the section, would be dropped without a word.
    stray = {number for number in range(starts[0] + 1, end) if number not in code} | {number for number, _, _ in marks if not starts[0] < number < end}
    if any(SHAPED.match(lines[number]) for number in stray - set(own)):
        return None
    found: list[tuple[int, dict[str, str]]] = []
    for number in range(starts[0] + 1, end):
        if number in own:
            if not (match := own[number]) or any(f["id"] == match[1].upper() for _, f in found):
                return None
            found.append((number, {"id": match[1].upper(), "kind": match[3].lower(), "summary": match[4], "tried": "", "location": match[2] or ""}))
        elif found and (tried := TRIED.match(lines[number])):
            found[-1][1]["tried"] = tried[1].strip()
        elif found and number not in code and SMALL_FIX.match(lines[number]):
            found[-1][1]["small"] = "yes"
        elif found and number not in code and (traced := TRACED.match(lines[number])):
            said = traced[1].strip(" *_`.").lower()
            # A word off the list, or a second cause, leaves it unknown, and the reviewer's own word goes no further.
            found[-1][1]["cause"] = said if said in FINDING_CAUSES and found[-1][1].get("cause", said) == said else UNKNOWN
    return found, end


def findings(text: str) -> list[dict[str, str]] | None:
    """What's under `## Findings`: each one's id, kind, summary, location and what was last tried. The reviewer writes this by hand, so no section or anything odd means none are known, which isn't the same as none."""
    parsed = _parsed(text)
    return None if parsed is None else [finding for _, finding in parsed[0]]


def check_verdict(text: str) -> str:
    """The `SAFE` or `NOT_SAFE` of a second check's report, or nothing where it leaves room for doubt."""
    lines = text.splitlines()
    code = fenced(lines)
    said = [line for number, line in enumerate(lines) if number not in code and VERDICT_SHAPED.match(line)]
    if len(said) != 1 or (parsed := _parsed(text)) is None or not (given := VERDICT.fullmatch(said[0])) or given[1] not in ("SAFE", "NOT_SAFE"):
        return ""
    found, end = parsed
    start = next(number for number, level, words in headings(lines) or [] if level == 2 and words.lower() == "findings")
    own = {number for number, _ in found}
    loose = any(line.strip() and not line.startswith("VERDICT:") for line in lines[start + 1 : min(own, default=end)])
    unfiled = any(BLOCKING_SHAPED.match(lines[number]) for number in range(start + 1, end) if number not in code and number not in own)
    return "" if loose or unfiled else given[1]


def addressed(text: str) -> dict[str, tuple[str, str]]:
    """How each finding under `## Addressed` was closed, and what was said, by id. A bullet written any other way says nothing, so its finding isn't settled."""
    return {match[1].upper(): (match[3].lower(), match[4].strip()) for line in section(text, "addressed") if (match := ADDRESSED.match(line))}


def _spans(text: str) -> list[tuple[dict[str, str], int, int]]:
    """Each finding with the lines it takes up: its first, and the one after its last."""
    found, end = _parsed(text) or ([], 0)
    lines = text.splitlines()
    # With no section after it, the last one stops at the verdict. One quoted in a code block isn't it.
    code = fenced(lines)
    end = next((n for n in range(found[-1][0], end) if n not in code and lines[n].startswith("VERDICT:")), end) if found else end
    return [(finding, number, found[i + 1][0] if i + 1 < len(found) else end) for i, (number, finding) in enumerate(found)]


def finding_blocks(text: str) -> dict[str, str]:
    """Each finding's whole text by id. The file and line are mostly in the body, not the summary."""
    lines = text.splitlines()
    return {finding["id"]: "\n".join(lines[start:end]).strip() for finding, start, end in _spans(text)}


def drop_findings(text: str, dropped: list[dict[str, str]]) -> str:
    """The report with these findings moved to `## Checked and dropped`, with why. A finding is the same one by id and summary. Applying it again changes nothing, and so does a drop that would lose another finding."""
    if not dropped:
        return text
    report, lines = text, text.splitlines()
    gone = {(d["id"], d["summary"]) for d in dropped}
    for finding, start, end in reversed(_spans(text)):
        if (finding["id"], finding["summary"]) in gone:
            del lines[start:end]
            if start < len(lines) and lines[start].startswith("#") and lines[start - 1].strip():
                lines.insert(start, "")
    text = "\n".join(lines).rstrip() + "\n"
    # Worded so it can't be read as a finding, which outside `## Findings` would leave none known.
    entries = [(f'- Dropped {d["id"]}, "{d["summary"]}":', d["reason"]) for d in dropped]
    added = [f"{start} {reason}" for start, reason in entries if not any(line.startswith(start) for line in lines)]
    result = _into_section(text, "Checked and dropped", added, before="needs you") if added else text
    kept = [f for f in findings(report) or [] if (f["id"], f["summary"]) not in gone]
    left = findings(result)
    if findings(report) is not None and (left is None or [f["id"] for f in left] != [f["id"] for f in kept]):
        return report
    return result


def as_notes(text: str, why: dict[str, str]) -> str:
    return as_kind(text, why, "blocking", "note")


def as_kind(text: str, why: dict[str, str], was: str, kind: str) -> str:
    """The report with these findings of one kind given another, by id, each saying why below its heading. Applying it again changes nothing."""
    lines = text.splitlines()
    for finding, start, end in reversed(_spans(text)):
        if finding["kind"] == was and (said := why.get(finding["id"])):
            lines[start] = KIND.sub(lambda mark: f"{mark[1]}{kind}", lines[start])
            if said not in lines[start:end]:
                lines[start + 1 : start + 1] = ["", said]
    return "\n".join(lines) + "\n"


def with_verdict(text: str, verdict: str) -> str:
    """The report with this word on its last VERDICT line."""
    *_, last = VERDICT.finditer(text)
    return f"{text[: last.start(1)]}{verdict}{text[last.end(1) :]}"


def _into_section(text: str, title: str, added: list[str], before: str = "") -> str:
    """The report with these lines at the end of a section, which it gains if there's none, ahead of the `before` section or the verdict. The verdict stays the last line."""
    lines = text.rstrip().splitlines()
    marks = headings(lines)
    code = fenced(lines) if marks is not None else {}  # a block left open would take in the verdict too
    marks = marks or []
    verdict = next((n for n in reversed(range(len(lines))) if n not in code and lines[n].startswith("VERDICT:")), len(lines))
    start = next((number for number, level, words in marks if level == 2 and words.lower() == title.lower()), None)
    if start is None:
        at = next((number for number, level, words in marks if level == 2 and words.lower() == before), verdict)
        added = [f"## {title}", "", *added]
    else:
        at = next((number for number, level, _ in marks if number > start and level <= 2), len(lines))
        at = min(at, verdict) if verdict > start else at
    head = "\n".join(lines[:at]).rstrip()
    return "\n".join([head, "", *added, "", *lines[at:]]).strip() + "\n"


def with_gaps(text: str, added: list[str]) -> str:
    """The text of a PR with these lines at the end of its `## Known gaps`, bar those it has. The rest stays as it was, line endings included."""
    has = {line.strip() for line in section(text, "known gaps")}
    if not (new := [line for line in dict.fromkeys(added) if line.strip() not in has]):
        return text
    ends = "\r\n" if "\r\n" in text else "\n"
    return _into_section(text.replace("\r\n", "\n"), "Known gaps", new, before="how to revert").replace("\n", ends)


def with_own_lines(text: str, title: str, stale: Callable[[str], Any], added: list[str]) -> str:
    """The text of a PR where the section holds these lines in place of the stale ones, and goes once nothing is in it. The rest stays as it was, line endings included."""
    lines = text.replace("\r\n", "\n").split("\n")
    marks = headings(lines)
    if marks is None:  # below a code block left open, no section would show
        return text if set(added) <= set(lines) else "\n".join([f"## {title}", "", *added, "", text])
    start = next((number for number, level, words in marks if level == 2 and words.lower() == title.lower()), len(lines))
    end = next((number for number, level, _ in marks if number > start and level <= 2), len(lines))
    body = lines[start + 1 : end]
    if [line.strip() for line in body if stale(line)] == added:
        return text
    kept = [line for line in body if not stale(line)]
    lines[start:end] = [*lines[start : start + 1], *kept] if any(line.strip() for line in kept) else []
    bare = "\n".join(lines)
    return (_into_section(bare, title, added, before="how to revert") if added else bare).replace("\n", "\r\n" if "\r\n" in text else "\n")


def review_report(text: str) -> dict[str, Any]:
    """A review's verdict, findings and risk, each empty where the report doesn't say."""
    return {"verdict": (verdicts(text) or [""])[-1], "findings": findings(text), "risk": risk_view(text)}


def with_needs_you(text: str, added: list[str]) -> str:
    """The report with these lines at the end of its `## Needs you` section, which it gains if there's none."""
    return _into_section(text, "Needs you", added)


def decisions(text: str) -> tuple[str, list[dict[str, str]]]:
    """How the asks fit together, and each ask, from the lines an agent writes for a person deciding. A repeated line starts the next one."""
    overview, found = "", []
    for line in section(text, "decision") or text.splitlines():
        if match := BRIEF_LINE.match(line.strip()):
            if match[1] == "Overview":
                overview = match[2].strip()
                continue
            if not found or match[1] in found[-1]:
                found.append({})
            found[-1][match[1]] = match[2].strip()
    return overview, found


def load_notes(path: Path) -> list[dict[str, Any]]:
    """The reviewer's notes. It writes this file by hand, so a bad one means no notes, not a stop."""
    try:
        notes = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(notes, list):
        return []
    return [n for n in notes if isinstance(n, dict) and isinstance(n.get("file"), str) and isinstance(n.get("line"), int) and n.get("note")]


def read_agent_file(path: Path) -> str | None:
    """The text of a file an agent writes, or None where there's none. Raises on all but a small regular file."""
    try:
        found = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(found.st_mode) or found.st_size > AGENT_FILE_LIMIT:
        raise ValueError(f"{path} isn't a regular file of at most {AGENT_FILE_LIMIT} bytes")
    # A swap for a link or a pipe after the check is neither followed nor waited on.
    with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), encoding="utf-8") as file:
        return file.read(AGENT_FILE_LIMIT)


def load_replies(path: Path) -> list[dict[str, Any]]:
    try:
        replies = json.loads(read_agent_file(path) or "")
    except Exception:
        return []
    if not isinstance(replies, list):
        return []
    return [r for r in replies if isinstance(r, dict) and r.get("reply") and (r.get("comment") is None or isinstance(r.get("comment"), int))]


def needs_you(path: Path) -> list[int | None]:
    """The comments a reply left to you as asking for more than a reply. load_replies drops their empty replies."""
    try:
        replies = json.loads(read_agent_file(path) or "")
    except Exception:
        return []
    if not isinstance(replies, list):
        return []
    return [r.get("comment") for r in replies if isinstance(r, dict) and r.get("needs_you") is True and (r.get("comment") is None or isinstance(r.get("comment"), int))]


def place(notes: list[dict[str, Any]], files: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Splits notes into hunk comments and those with nowhere to go. Hunk refuses a note outside the diff, so those wait on the first changed line, and hunk-pr-push posts them as the PR-level comment."""
    ranges = {f["path"]: [h["newRange"] for h in f["hunks"] if h["newRange"][0] >= 1 and h["newRange"][0] <= h["newRange"][1]] for f in files}
    first = next(((path, found[0][0]) for path, found in ranges.items() if found), None)
    placed, outside = [], []
    for note in notes:
        if any(first <= note["line"] <= last for first, last in ranges.get(note["file"], [])):
            placed.append({"filePath": note["file"], "newLine": note["line"], "summary": note["note"], "author": "workshop"})
        elif first:
            where = next(iter(ranges.get(note["file"], [])), None)
            path, line = (note["file"], where[0]) if where else first
            placed.append({"filePath": path, "newLine": line, "summary": f"PR-level: {note['file']}:{note['line']} {note['note']}", "author": "pr-level"})
        else:
            outside.append(note)
    return placed, outside
