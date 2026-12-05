"""Places the fresh reviewer's notes on the diff, for a person to read in hunk."""

import json
import re
from pathlib import Path
from typing import Any


RISK_LINE = re.compile(r"^[-*\s]*(Risk|Safe|Confidence):\*{0,2}\s*(.+?)[\s.*]*$")
SAFE = ("new tests", "docs", "logging", "refactor with no behaviour change", "dead code removal", "patch dependency bump")
HEADING = re.compile(r"^(#{1,6})(?:\s+(.*?))?\s*$")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
FINDING = re.compile(r"^(F\d+) +(blocking|note|needs you): +(.+)$", re.IGNORECASE)
# A line that reads as a finding, however it's marked up.
SHAPED = re.compile(r"^[\s>#*_`+\[(|-]*(?:\d+[.)][\s*_`\[]*)?F\d+\b[^A-Za-z0-9]*(?:blocking|note|needs you)\b[*_` ]*(?:[:|)\]–—-]|$)", re.IGNORECASE)
TRIED = re.compile(r"^[-*\s]*\**Tried:\**\s*(.+)$")
BRIEF_LINE = re.compile(r"^(?:[-*\s]*|\S+ asks: )\**(Overview|What|Why|Background|Bottom line|Ask):\*{0,2}\s*(.+)$")


def section(text: str, heading: str) -> list[str]:
    """The lines under a report's heading, subheadings included."""
    found: list[str] = []
    depth = 0
    for line in text.splitlines():
        level = len(line) - len(line.lstrip("#"))
        if level and not depth and line.lstrip("#").strip().lower() == heading:
            depth = level
        elif level and depth and level <= depth:
            depth = 0
        elif depth and line.strip() and not line.startswith("VERDICT:"):
            found.append(line)
    return found


def risk_view(text: str) -> dict[str, Any] | None:
    """The reviewer's rating of a change it passed. It writes this by hand, so anything missing or odd means no rating. `safe` is empty when part of the change falls in no safe category."""
    verdicts = re.findall(r"^VERDICT: ([A-Z_]+)\s*$", text, re.MULTILINE)
    found = [match for line in section(text, "risk") if (match := RISK_LINE.match(line.replace("`", "").strip()))]
    said = {match[1]: match[2].lower() for match in found}
    if verdicts[-1:] != ["PASS"] or len(found) != 3 or len(said) != 3:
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


def findings(text: str) -> list[dict[str, str]] | None:
    """What's under `## Findings`: each one's id, kind, summary and what was last tried. The reviewer writes this by hand, so no section or anything odd means none are known, which isn't the same as none."""
    lines = text.splitlines()
    marks = headings(lines)
    starts = [number for number, level, words in marks or [] if level == 2 and words.lower() == "findings"]
    if marks is None or len(starts) != 1:
        return None
    # A `#` line doesn't end the section: it's likelier a comment left out of a code block, with findings after it.
    end = next((number for number, level, _ in marks if number > starts[0] and level == 2), len(lines))
    own = {number: words for number, level, words in marks if starts[0] < number < end and level == 3}
    code = fenced(lines)
    # A finding written some other way, or after the section, would be dropped without a word.
    stray = {number for number in range(starts[0] + 1, end) if number not in code} | {number for number, _, _ in marks if not starts[0] < number < end}
    if any(SHAPED.match(lines[number]) for number in stray - set(own)):
        return None
    found: list[dict[str, str]] = []
    for number in range(starts[0] + 1, end):
        if number in own:
            if not (match := FINDING.match(own[number])) or any(f["id"] == match[1].upper() for f in found):
                return None
            found.append({"id": match[1].upper(), "kind": match[2].lower(), "summary": match[3], "tried": ""})
        elif found and (tried := TRIED.match(lines[number])):
            found[-1]["tried"] = tried[1].strip()
    return found


def review_report(text: str) -> dict[str, Any]:
    """A review's verdict, findings and risk, each empty where the report doesn't say."""
    verdicts = re.findall(r"^VERDICT: ([A-Z_]+)\s*$", text, re.MULTILINE)
    return {"verdict": verdicts[-1] if verdicts else "", "findings": findings(text), "risk": risk_view(text)}


def with_needs_you(text: str, added: list[str]) -> str:
    """The report with these lines at the end of its `## Needs you` section, which it gains if there's none. The verdict stays the last line."""
    lines = text.rstrip().splitlines()
    marks = headings(lines) or []
    verdict = next((n for n in reversed(range(len(lines))) if lines[n].startswith("VERDICT:")), len(lines))
    start = next((number for number, level, words in marks if level == 2 and words.lower() == "needs you"), None)
    if start is None:
        at, added = verdict, ["## Needs you", "", *added]
    else:
        at = next((number for number, level, _ in marks if number > start and level <= 2), len(lines))
        at = min(at, verdict) if verdict > start else at
    before = "\n".join(lines[:at]).rstrip()
    return "\n".join([before, "", *added, "", *lines[at:]]).strip() + "\n"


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


def load_replies(path: Path) -> list[dict[str, Any]]:
    try:
        replies = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(replies, list):
        return []
    return [r for r in replies if isinstance(r, dict) and r.get("reply") and (r.get("comment") is None or isinstance(r.get("comment"), int))]


def needs_you(path: Path) -> list[int | None]:
    """The comments a reply left to you as asking for more than a reply. load_replies drops their empty replies."""
    try:
        replies = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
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
