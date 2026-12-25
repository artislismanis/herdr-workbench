"""What the board shows, as plain data. Nothing here touches curses, so tests read it directly."""

import base64
import hashlib
import json
import re
import textwrap
import time
import unicodedata
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property, lru_cache
from itertools import groupby
from pathlib import Path
from typing import Any, NamedTuple

from . import settle
from .backlog import COLUMNS, SNAPSHOT
from .edit_rights import NONE, counted, rights
from .engine_base import BASES, CHECKED, CI_SETTLE, EDIT_FILE, FAILED_CHECKS, MERGE_HEADS, MERGES, PLACES, PR_BODY, REFUSED_EDIT, YOUR_REVIEW_FILES, hidden_notes, hooks_of
from .pipeline import shipped
from .prs import FAILING
from .review import section
from .said import in_files
from .settle import Hold, asleep
from .events import came_back
from .store import Run, Store, read_state, stamp
from .tools import SHARED_SETTINGS
from .throttle import DEFAULTS, Hours, ahead, hours_of, working
from .usage import DAY, KEEP_DAYS, by_load, outlook, top, totals, week_cost

Usage = dict[str, tuple[float, float]]
Work = Hours  # your hours, from the throttle's settings
WORK: Work = hours_of(DEFAULTS)

HEADINGS = {"stop": "Needs you", "wait": "Needs you", "working": "With agents", "finished": "With people"}
ORDER = ("stop", "wait", "working", "finished")
COLOURS = {"stop": "red", "wait": "yellow", "working": "green", "finished": "others"}
BAD_EVENTS = ("stop", "check_failed", "move_failed", "report_failed", "write_gave_up")
GOOD_EVENTS = ("finished", "approved", "landed")
MOVES = {"you": "Needs you", "others": "With people", "done": "Done lately"}
RESPOND = ("changes requested", "comments to address")
ASK_AGAIN = "re-review"  # on your own PR, where it's yours to ask for
WORDS = ("held", "fix", "ask", "check", "merge", "respond", "review", "working", "stalled", "waiting", "preprod", "merged", "closed", "dropped", "done")  # every word a row can say. Waiting on you, what you do; otherwise working, waiting or how it ended
REASONS = {"needs review": "asked of you", "open": "not asked of you", "checks failing": ""}  # the facts beside it say CI failing
OWNER = {True: "", False: "theirs"}  # the colour of a row's tab symbol: yours plain like the titles, others' grey, and darker than the selection when selected
SIGNS = {"Now": "✱", "Backlog": "☰", "Delivery": "▸", "Review": "⌕", "Operate": "⟳", "Shipped": "✓", "Usage": "⧖"}  # on each tab, and on Now rows to say which tab they belong to. One column wide, so rows line up
NEXT_UP = ("held", "fix", "ask", "check", "merge", "respond", "review")  # what waiting on you says: what you do next, closest to done first, as finishing frees someone. Unstopping a run comes before all of it
YOUR_MOVE = {"draft": "draft", "checks failing": "fix", "approved": "merge", "ready to merge": "merge", "you approved": "merge"}  # your own PR, by its state. The rest of yours is respond
CI_DOTS = {"SUCCESS": "green", "FAILURE": "red", "ERROR": "red", "PENDING": "yellow", "EXPECTED": "yellow"}
PACE_AMBER, PACE_RED = 10, 25  # points ahead of an even pace, so a busy start isn't an alarm
MACHINE_AMBER, MACHINE_RED = 75, 90
COLUMN_COLOURS = {"new": "others", "planned": "mine", "designed": "yellow", "queued": "green"}  # never grey, which is the selection
REVIEW_MARKS = {"APPROVED": ("✓", "green"), "CHANGES_REQUESTED": ("✗", "red")}
MAX_LINES = 2000
APPLY = "apply"  # as good as a yes to a diff to a protected file, in the terminal that shows it
EDIT_WARNING = "New rights can take effect at once in this run, before the PR is reviewed."
EDIT_HALF = "Workshop stopped partway through this edit, so it may be half in place. Say yes again to finish it."
# Printable to Python, yet nothing a person can see.
BLANK = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0000-\U000e0fff]")
WORK_ITEM_LINES = 8  # of the work item under Needs you. All of it is in work-item.md
FINDINGS = 12  # lines of a stopped step's findings in the detail. The whole report is a click away
BAD_VERDICTS = ("CHANGES_NEEDED", "BLOCKED", "FAILED")
COMPANIONS = ("notes.json", "replies.json", "proposals.json")  # what the last agent writes beside its report, round by round
FILE_NOTES = {"replies.json": "draft replies", "proposals.json": "proposals", "proposals-answered.json": "proposals as you answered them", "answers.md": "your answers", "context.md": "others' comments", "feedback.md": "your rejections", "notes.json": "line notes", "security-notes.json": "line notes", "design-note.md": "design note", "ask.md": "the open question", EDIT_FILE: "a protected file's diff", REFUSED_EDIT: "a diff not applied", "merge-heads.json": "heads to merge", "lead.json": "Operator's look", "pr.md": "PR text", "ci-live.json": "checks as seen", "copilot-replies-posted.json": "replies posted", "rework-plan.md": "your review's plan", "pr-context.md": "the PR as agents saw it", "onto.md": "the move onto the base"}
LIMITED = "GitHub's hourly limit is used up, so this is from the last update. It clears within the hour."
DONE_HOURS = 24  # how long finished work stays on Delivery and Review, unless the config's done_hours says otherwise
OPERATE_HOURS = 72  # after the merge things move slower
KEY_WIDTH = 24  # of a work item on the Backlog, as a Markdown work item's key can be as long as its title
NOTE_WIDTH = 18  # a long title leaves a skip or a talk this much of its Backlog row
WHY_WIDTH = 40  # what a merge waits for or a hold says, cut here so the title keeps its room
WHO_WIDTH = 100  # narrower than this, the who column goes, as the title says more. By width, so every tab drops it together
STALE_AMBER = 3600  # working seconds waiting on you


HOLDS_PLACE = "\0"  # in no text that `clean` has read


class Span(NamedTuple):
    text: str
    style: str = ""
    action: str | tuple[str, str] = ""  # a key or tab to press, or what a click selects


@dataclass
class Line:
    spans: list[Span] = field(default_factory=list)
    run: Run | None = None
    pr: dict[str, Any] | None = None
    path: str = ""
    asked: str = ""  # a question from the Principal, which has no run and no PR

    @property
    def text(self) -> str:
        return "".join(span.text for span in self.spans)

    @property
    def style(self) -> str:
        return self.spans[0].style if self.spans else ""

    @property
    def ref(self) -> tuple[str, str] | None:
        if self.path:
            return ("#file", self.path)
        if self.asked:
            return ("#ask", self.asked)
        if self.pr:
            return ("#pr", self.pr["url"])
        return (self.run.repo, self.run.key) if self.run else None


def refs(line: Line) -> list[tuple[int, tuple[str, str]]]:
    """What a line lets you select, with its column."""
    if line.ref:
        return [(0, line.ref)]
    found, x = [], 0
    for span in line.spans:
        if isinstance(span.action, tuple):
            found.append((x, span.action))
        x += columns(span.text)
    return found


def only(lines: list[Line], text: str, questions: bool = False) -> list[Line]:
    """The rows that match, under their headings. A heading with none goes, and so does what isn't a row. `questions` keeps those of the Principal, which no repo's chip matches."""
    kept: list[Line] = []
    heading: Line | None = None
    for line in lines:
        if refs(line) and (text.lower() in line.text.lower() or questions and line.asked):
            kept += [*([plain()] if kept and heading else []), *([heading] if heading else []), line]
            heading = None
        elif line.text.startswith("─ "):
            heading = line
    return kept or [plain(f"  Nothing matches {text}.", "dim")]


def plain(text: str = "", style: str = "") -> Line:
    return Line([Span(text, style)])


def wrapped(text: str, width: int, style: str = "") -> list[Line]:
    """For the detail views: lists stay one line per row, so the full text lives here."""
    text, room = clean(text), max(width, 20)
    if not text.isascii() and any(width_of(c) == 2 for c in text):  # `textwrap` counts letters, so a wide one holds a spare place
        text, room = "".join(c + HOLDS_PLACE * (width_of(c) - 1) for c in text), room - 1
    return [plain(part.replace(HOLDS_PLACE, ""), style) for part in textwrap.wrap(text, room, break_on_hyphens=False)]


def clean(text: str) -> str:
    """Work item text comes from other people, so nothing in it reaches the terminal as a control."""
    if text.isprintable():
        return text
    return "".join(c if c.isprintable() else "" if unicodedata.category(c) == "Cf" else " " for c in text)  # GitHub puts zero-width spaces after each slash in a path


def visible(text: str) -> str:
    """The text with a code such as <U+200B> for each character that wouldn't show."""
    return "".join(c if c in "\n\t" or c.isprintable() and not BLANK.match(c) else f"<U+{ord(c):04X}>" for c in text)


def digest_of(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def edit_digest(record: dict[str, Any]) -> str:
    """What the yes to a diff carries: a hash over each file before and after, the reasons, and whether its hooks are accepted."""
    return digest_of(json.dumps(record, sort_keys=True).encode())


def edit_hooks(files: dict[str, list[list[Any]]]) -> str:
    """The hooks the diff leaves in the shared settings, as `hooks_of` gives them, or nothing where it doesn't change them."""
    old, new = (hooks_of(base64.b64decode(side[1]).decode(errors="replace")) if side else "" for side in files.get(SHARED_SETTINGS, [[], []]))
    return new if new != old else ""


def _edit_rights(run: Run) -> list[tuple[str, str]] | None:
    """Each right the diff changes, read afresh from the bytes a yes writes, or None where that record was altered."""
    return rights(run.edit_shown["files"]) if edit_digest(run.edit_shown) == run.edit_digest else None


def edit_counts(run: Run) -> list[str]:
    """One line for the board, which holds no diff."""
    return [] if (found := _edit_rights(run)) is None else [counted(found)]


def edit_card(run: Run, listed: bool = True) -> list[str]:
    """What the terminal prints above the diff: the ask, each right that changes, a line for each file with its reason, then what a yes means. Not `listed` where the diff is another one by now."""
    asked, *reasons = run.reason.splitlines()
    found = _edit_rights(run) if listed else None
    told = [] if found is None else [visible(line).replace("\n", "<U+000A>").replace("\t", "<U+0009>") for _, line in found] or [f"{NONE} Read the diff all the same."]
    lines = [asked, *told, *reasons, EDIT_WARNING, *[EDIT_HALF] * run.edit_write]
    if edit_digest(run.edit_shown) != run.edit_digest or not (hooks := edit_hooks(run.edit_shown["files"])):
        return lines
    lines.append("A yes also accepts these hooks, which run outside the deny list:" if run.edit_shown["accepts"] else "A yes does not accept these hooks, as the checkout already holds hooks you haven't accepted. The run stops over them next:")
    try:
        return [*lines, *(f"- `{visible(event)}`: `{visible(json.dumps(each, ensure_ascii=False))}`" for event, each in json.loads(hooks).items())]
    except (ValueError, AttributeError, RecursionError):
        return [*lines, f"- `{SHARED_SETTINGS}` can't be read as settings, so look for its hooks in the diff"]


def width_of(c: str) -> int:
    return 0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1


@lru_cache(maxsize=1 << 16)  # far more texts than one draw holds, or a draw would measure each again
def columns(text: str) -> int:
    return len(text) if text.isascii() else sum(map(width_of, text))  # every ASCII character is one column


@lru_cache(maxsize=1 << 16)  # a draw cuts the same long titles again, one character at a time
def cell(text: str, width: int) -> str:
    """Exactly `width` columns on screen, so rows line up whatever the text."""
    text = clean(text)
    used = columns(text)
    if used > width:
        kept, used = 0, 0
        for c in text:
            if used + width_of(c) > width - 1:
                break
            kept, used = kept + 1, used + width_of(c)
        text, used = text[:kept] + "…", used + 1
    return text + " " * (width - used)


def ago(seconds: float) -> str:
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{int(seconds // size)}{unit}"
    return f"{int(seconds)}s"


def name(run: Run) -> str:
    return f"{run.repo}/{run.key}"


def number_of(url: str) -> str:
    return url.rsplit("/", 1)[-1]


def row_name(run: Run) -> str:
    """For a row alone, so the filter finds it by its work item or its PR."""
    return f"{name(run)} #{number_of(run.pr)}" if run.pr else name(run)


def checks_hold(pr: dict[str, Any]) -> str:
    checks = pr.get("checks", "")
    return "checks red" if checks in FAILING else "checks pending" if checks not in ("", "SUCCESS") else ""


def completed(run: Run) -> bool:
    return run.stands == "finished" and run.landed != "dropped"


def step_id(run: Run) -> str:
    return run.current["id"] if run.current else "finished"


def rule(title: str, width: int) -> Line:
    return Line([Span(f"─ {title} ", "bold"), Span("─" * max(width - columns(title) - 5, 0), "dim")])


def first_line(error: str) -> str:
    """Tools explain themselves over many lines, and the first says what to do."""
    return error.splitlines()[0]


def stage_groups(steps: list[dict[str, Any]]) -> list[list[int]]:
    """Step indexes by stage, in order. A step without a stage stands alone."""
    return [[index for index, _ in group] for _, group in groupby(enumerate(steps), lambda pair: pair[1].get("stage") or pair[0])]


def done_all(run: Run) -> bool:
    """A run that stopped after one stage has only done that far."""
    return completed(run) and not run.until


def stage_state(run: Run, indexes: list[int]) -> tuple[str, str, str]:
    """A stage's mark, colour and word, summed from its steps. Amber waits on a person or had to go round again, and stays amber."""
    steps = run.pipeline["steps"]
    if run.step < indexes[0] and not done_all(run) or (completed(run) and run.until and run.step <= indexes[0]):
        return "○", "dim", "not started"
    here = not completed(run) and run.step in indexes
    reworked = any(run.loops.get(steps[index]["id"]) for index in indexes)
    if here and run.landed == "dropped":
        return "◐", "red", "dropped"
    if here and run.stands == "stop":
        return "◐", "red", "held"
    if here and run.stands == "wait":
        return "◐", "yellow", "held"
    if here:
        return "◐", "yellow" if reworked else "green", "reworking" if reworked else "working"
    return "●", "yellow" if reworked else "green", "done after rework" if reworked else "done"


def moved_at(events: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    """When each run last moved, which its age counts from. What you did is left out, as a talk leaves it stopped."""
    return {(e["repo"], e["key"]): e["at"] for e in events if e["type"] not in ("intervened", "watching", "watch_stopped", "board_ask", "decided") and not e.get("scorer")}  # the watch and the scorers change nothing you're waiting to do


def stopped_at(events: list[dict[str, Any]]) -> dict[tuple[str, str], float]:
    """When each run last stopped for you."""
    return {(e["repo"], e["key"]): stamp(e["at"]) for e in events if e.get("held_as") in ("stop", "wait")}


def recent(events: list[dict[str, Any]], count: int) -> list[Line]:
    lines = []
    for e in reversed([e for e in events if e["type"] not in ("spent", "intervened", "shadow", "watch_read", "finding", "scored", "board_ask", "board_session", "board_timing", "decided")][-count:]):
        style = "red" if e.get("held_as", e["type"]) in BAD_EVENTS else "green" if e["type"] in GOOD_EVENTS or e.get("state") == "done" else "dim"
        what = " ".join(part for part in (e["type"] if e["type"] != "step" else "", e.get("step", ""), e.get("state", "")) if part)
        what += f" by {e['by']}, not approved" if e["type"] == "merged" and not e.get("approved") else ""
        lines.append(Line([Span("  ● ", style), Span(e["at"][5:16].replace("T", " ") + "  ", "dim"), Span(cell(f"{e['repo']}/{e['key']}", 24) + " ", "dim"), Span(clean(what))]))
    return lines


def block(style: str) -> str:
    """A status as a coloured block. Finished work is plain text, so grey blocks stay the buttons'."""
    return style if style == "dim" else f"on-{style}"


def run_style(run: Run) -> str:
    return block("dim" if run.landed else COLOURS[run.stands])


def limit_style(window: str, used: float, left: float) -> str:
    """Green lasts until the reset at this rate, however much is used. Amber and red are ahead of that."""
    over = ahead(window, used, left)
    return "red" if used >= 100 or over > PACE_RED else "yellow" if over > PACE_AMBER else "green"


def calm(style: str) -> str:
    """Colour means something needs a look, so all's well is plain."""
    return "" if style == "green" else style


def to_go(seconds: float) -> str:
    """Time to a reset, the way Claude's status line shows it."""
    days, hours, minutes = int(seconds // 86400), int(seconds % 86400 // 3600), int(seconds % 3600 // 60)
    return f"{days}d{hours}h" if days else f"{hours}h{minutes}m" if hours else f"{minutes}m"


def machine_style(value: float) -> str:
    return "red" if value > MACHINE_RED else "yellow" if value > MACHINE_AMBER else "green"


def usage_line(usage: Usage, machine: dict[str, Any] | None) -> list[Span]:
    """What you've got left, quietly, under the tabs. A number is coloured only when it needs a look."""
    parts = [(window, used, calm(limit_style(window, used, left)), f" ({to_go(left)})" if left else "") for window, (used, left) in usage.items()]
    sizes = {"cpu": f" of {machine.get('cores')}" if machine and machine.get("cores") else "", "ram": f" of {machine.get('memory'):.0f}G" if machine and machine.get("memory") else ""}
    parts += [(name.upper(), machine[name], calm(machine_style(machine[name])), sizes[name]) for name in ("cpu", "ram")] if machine else []
    return [span for name, value, style, time in parts for span in (Span(f" {name} ", "dim"), Span(f"{value:.0f}%", style), Span(time, "dim"), Span(" "))]


def count(n: float) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e4 else f"{n:.0f}"


def bar(value: float, wide: int) -> str:
    filled = round(max(0.0, min(value, 100.0)) / 100 * wide)
    return "█" * filled + "░" * (wide - filled)


LIMIT_BAR, LOAD_BAR = 20, 12
SPARE = 30  # points of the week left at this pace that are worth spending


def advice(usage: Usage, now: float) -> str:
    """One thing to do about the two limits together. The week is the hard one: a 5h window comes back in hours."""
    (five, five_left), (week, week_left) = usage.get("5h", (0, 0)), usage.get("7d", (0, 0))
    five_end, five_out = outlook("5h", five, five_left)
    week_end, week_out = outlook("7d", week, week_left)
    if week_out:
        return f"the week runs out {datetime.fromtimestamp(now + week_out):%a %H:%M}, before its reset. Start only what matters."
    if five_out:
        return f"the 5h limit runs out before its reset at {datetime.fromtimestamp(now + five_left):%H:%M}. The week has room, so wait for that rather than slow down."
    if week_end is not None and week_end <= 100 - SPARE:
        return f"the week will have {100 - week_end:.0f}% to spare. Run sweeps and prepare work items now."
    if five_end is None and week_end is None:
        return "too early in both windows to tell."
    return "on pace for both. Carry on."


def limits_view(usage: Usage, rows: list[dict[str, Any]], now: float, width: int) -> list[Line]:
    """The 5h and weekly limits together: what's left, whether this pace lasts to each reset, and what to do about it."""
    lines = [rule("Limits", width)]
    for window, label in (("5h", "5h"), ("7d", "Week")):
        used, left = usage.get(window, (0, 0))
        style = calm(limit_style(window, used, left))
        reset = f"resets {datetime.fromtimestamp(now + left):%a %H:%M} ({to_go(left)})" if left else "no reset yet"
        end, out = outlook(window, used, left)
        if end is None:
            said = "too early in the window to tell the pace"
        elif out:
            said = f"at this pace: runs out in {to_go(out)}, {to_go(left - out)} before the reset"
        else:
            said = f"at this pace: {end:.0f}% by the reset, lasts" + (f", {100 - end:.0f}% spare" if window == "7d" else "")
        lines += [Line([Span(f"  {label:6}"), Span(bar(used, LIMIT_BAR), style or "mine"), Span(f" {used:3.0f}% used   ", style), Span(reset, "dim")]), plain(f"        {said}", "red" if out else "dim")]
    week, week_left = usage.get("7d", (0, 0))
    if (cost := week_cost(rows, now)) and week_left:
        windows = (100 - week) / cost
        lines += [plain(), plain(f"  Room: the week has about {windows:.0f} full 5h windows left, {windows / max(week_left / DAY, 1):.1f} a day."), plain(f"        A full 5h window takes about {cost:.0f}% of the week.", "dim")]
    return [*lines, plain(), Line([Span("  Tip:  ", "bold"), Span(advice(usage, now))]), plain()]


def machine_view(rows: list[dict[str, Any]], machine: dict[str, Any] | None, now: float, width: int) -> list[Line]:
    """Peaks by how many agents were open, against what WSL has, to see whether more at once uses it up."""
    cores, memory = (machine or {}).get("cores"), (machine or {}).get("memory")
    lines = [rule(f"Machine: {cores} cores, {memory:.0f}G of memory" if cores and memory else "Machine", width)]
    found = by_load(rows, now)
    if not found:
        return [*lines, plain("  No samples with agents in them yet.", "dim"), plain()]
    ram_of = lambda pct: f" {pct * memory / 100:.0f}G" if memory else ""  # noqa: E731
    cpu_of = lambda pct: f" {pct * cores / 100:.1f} cores" if cores else ""  # noqa: E731
    lines.append(plain(f"  {'agents':8} {'samples':>7}   {'RAM peak':{LOAD_BAR + 12}}   CPU peak", "dim"))
    for row in found:
        ram, cpu = calm(machine_style(row["ram"])), calm(machine_style(row["cpu"]))
        lines.append(Line([Span(f"  {row['agents']:8} {row['samples']:>7}   "), Span(bar(row["ram"], LOAD_BAR), ram or "mine"), Span(cell(f" {row['ram']:3.0f}%{ram_of(row['ram'])}", 12), ram), Span("   "), Span(bar(row["cpu"], LOAD_BAR), cpu or "mine"), Span(f" {row['cpu']:3.0f}%{cpu_of(row['cpu'])}", cpu)]))
    worst = max(found, key=lambda row: max(row["ram"], row["cpu"]))
    if max(worst["ram"], worst["cpu"]) <= MACHINE_AMBER:
        said = f"  Headroom: the busiest moment used {worst['ram']:.0f}% of RAM{f' ({ram_of(worst["ram"]).strip()})' if memory else ''} and {worst['cpu']:.0f}% of CPU. More agents at once haven't strained WSL."
        return [*lines, plain(said, "dim"), plain()]
    name = "RAM" if worst["ram"] >= worst["cpu"] else "CPU"
    return [*lines, plain(f"  Headroom: with {worst['agents']} agents open, {name} reached {max(worst['ram'], worst['cpu']):.0f}%. Give WSL more, or run fewer at once.", "yellow"), plain()]


PERIODS = (("Today", 1), ("Week", 7), ("Month", KEEP_DAYS))


class LogFigures(NamedTuple):
    """All the Usage tab takes from the log, which the board keeps. The limits, the machine and the samples stay live."""

    spent: bool
    totals: dict[str, dict[str, Any]]  # by period, with no sample in them
    top: tuple[str, str]
    lead: list[Line]


def log_figures(events: list[dict[str, Any]], now: float, width: int) -> LogFigures:
    spent = [e for e in events if e["type"] == "spent"]
    return LogFigures(bool(spent), {label: totals([], spent, now, days) for label, days in PERIODS}, top(spent, now), lead_view(events, now, width))


def usage_view(rows: list[dict[str, Any]], events: list[dict[str, Any]], machine: dict[str, Any] | None, now: float, width: int = 120, usage: Usage | None = None, kept: LogFigures | None = None) -> list[Line]:
    """Limits first, as they're what runs out, then whether the machine keeps up, then what it all took."""
    found_in_log = kept or log_figures(events, now, width)
    lines = limits_view(usage or {}, rows, now, width)
    if not rows and not found_in_log.spent:
        return [*lines, plain("  No samples yet. One arrives every 5 minutes.", "dim")]
    lines += [*machine_view(rows, machine, now, width), rule("Totals", width)]
    for label, days in PERIODS:
        found = found_in_log.totals[label] | {"agents": totals(rows, [], now, days)["agents"]}
        lines.append(plain(f"  {label:8}{found['agents']:.0f} agents at once   {count(found['tokens_in'])} tokens in, {count(found['tokens_out'])} out   ${found['spend']:.2f}"))
    model, step = found_in_log.top
    lines += [plain(f"  Most of this week's spend: {model}, on {step}", "dim")] if model else []
    return lines + found_in_log.lead


def lead_view(events: list[dict[str, Any]], now: float, width: int) -> list[Line]:
    """What the Operator did this week: the questions it answered from your decisions, the stops it retried, and those it left you."""
    recent = lambda e, days: now - stamp(e["at"]) < days * 86400  # noqa: E731
    week = [e for e in events if e["type"] in ("lead_answered", "lead_retried", "lead_left") and recent(e, 7)]
    today = sum(e.get("usd", 0) for e in events if e["type"] == "spent" and e.get("step") == "operator" and recent(e, 1))
    if not week and not today:
        return []
    answered, retried = (sum(e["type"] == kind for e in week) for kind in ("lead_answered", "lead_retried"))
    lines = [rule("Operator", width), plain(f"  This week {answered} answered, {retried} retried, {len(week) - answered - retried} left for you   ${today:.2f} today")]
    for e in reversed(week[-5:]):
        what = {"lead_answered": f"answered from: {e.get('rule', '')}", "lead_retried": f"retried {e.get('step', '')}: {e.get('why', '')}"}.get(e["type"], f"left for you, suggests: {e.get('suggest', '')}")
        lines.append(plain(cell(f"  {e['key']}  {clean(what)}", width), "dim"))
    return lines


def doing(run: Run) -> str:
    """A run's word: what you do next while it waits on you, working while an agent has it, waiting while people do, and how it ended."""
    if run.landed in ("merged", "closed", "dropped"):
        return "done" if run.deployed == "prod" else run.landed
    if run.landed or (run.stands == "finished" and not run.with_you and run.on_a_pr):
        return "done"
    if run.analysing and run.stands == "wait" and run.current and run.current["kind"] == "gate":
        return "review"  # a report to read, which waits its turn with the PRs to review
    if heading(run) == "Needs you":
        return "held" if run.stands in ("stop", "wait") or run.your_turn else "check"
    if run.deployed == "preprod" and run.stands != "working":  # merged to the branch before prod, so it waits on a promotion, not on reviewers
        return "preprod"
    if run.stands == "working" and run.stalled:
        return "stalled"
    return "working" if run.stands == "working" and not run.wake_at and not run.queued_at else "waiting"


def rank(word: str, run: Run | None = None) -> int:
    return 2 * (NEXT_UP.index(word) if word in NEXT_UP else len(NEXT_UP)) + (word == "held" and run is not None and run.stands != "stop")


def heading(run: Run) -> str:
    if run.on_data and run.stands == "wait":
        return HEADINGS["finished"]
    return "Needs you" if run.with_you or run.your_turn else HEADINGS[run.stands]


def deliveries(runs: list[Run], events: list[dict[str, Any]], title: Callable[[Run], str], width: int = 120, now: float = 0.0, ci: Callable[[str], str] = lambda url: "", work: Work = WORK, keep_hours: float = DONE_HOURS, standing: "Standing | None" = None, expanded: bool = False) -> list[Line]:
    return run_groups(runs, events, title, width, now, ci, work, keep_hours, standing, "Delivery", expanded) or [plain("  No work items picked up yet.", "dim")]


def run_groups(runs: list[Run], events: list[dict[str, Any]], title: Callable[[Run], str], width: int, now: float = 0.0, ci: Callable[[str], str] = lambda url: "", work: Work = WORK, keep_hours: float = DONE_HOURS, standing: "Standing | None" = None, tab: str | None = None, expanded: bool = False) -> list[Line]:
    """One tab's rows. Handed only some runs, it takes them all as its own."""
    found = (standing or Standing(runs, [], lambda r: False, events, now, hours=keep_hours, operate=keep_hours)).on(tab if standing else None)
    return tab_rows(found, title, ci, width, now, work, expanded)


def tab_rows(found: dict[str, list["Row"]], title: Callable[[Run], str], ci: Callable[[str], str], width: int, now: float, work: Work, expanded: bool, now_tab: bool = False) -> list[Line]:
    """Each heading with its rows in one shape. Finished work is a count until you ask for the list, so the live rows stay in view. Now lists only what's to do, and counts what's put aside."""
    shown = ("Needs you", MERGES_ITSELF, HELD, "With agents", *(["Snoozed"] if expanded else [])) if now_tab else (*LIVE_GROUPS, *([DONE] if expanded else []))
    lines = rows_under({group: [row_item(row, title, ci) for row in found[group]] for group in shown}, width, now, work)
    counted = "Snoozed" if now_tab else DONE
    return [*lines, plain(f"  {counted} {len(found[counted])}", "dim"), plain()] if found[counted] and counted not in shown else lines


def rows_under(groups: dict[str, list["Item"]], width: int, now: float, work: Work) -> list[Line]:
    """Each group under its heading and count, in one row shape, with columns sized across them all so they line up."""
    shown = [item for items in groups.values() for item in items]
    sizes = max((columns(item.name) for item in shown), default=0), min(max((columns(item.who) for item in shown), default=0), WHY_WIDTH), max((len(str(item.number)) for item in shown if item.number), default=0)
    return [line for heading_name, items in groups.items() if items for line in (rule(f"{heading_name} {len(items)}", width), *(item_row(item, sizes, width, now, work) for item in items), plain())]


def operations(runs: list[Run], events: list[dict[str, Any]], title: Callable[[Run], str], schedule: list[dict[str, Any]], now: float, width: int = 120, ci: Callable[[str], str] = lambda url: "", work: Work = WORK, keep_hours: float = DONE_HOURS, standing: "Standing | None" = None, expanded: bool = False) -> list[Line]:
    """After the merge: getting it live, then looking after it. What a sweep turns up becomes a work item on the Backlog."""
    lines = run_groups(runs, events, title, width, now, ci, work, keep_hours, standing, "Operate", expanded) or [plain("  Nothing merged or swept yet.", "dim"), plain()]
    return [*lines, rule("Sweeps", width), *(sweep_row(item, now) for item in schedule)] if schedule else [*lines, rule("Sweeps", width), plain("  None scheduled. A repo lists them in its config, as `sweeps = { docs = \"monthly\" }`.", "dim")]


def sweep_row(item: dict[str, Any], now: float) -> Line:
    """Enter runs one now, whatever its calendar says."""
    last = f"ran {ago(now - item['last'])} ago" if item["last"] else "not run yet"
    left = item["last"] + item["every"] - now if item["last"] else 0
    then = "running now" if item.get("going") else "" if not item["every"] else "next in " + to_go(left) if left > 0 else "due"
    cadence = "by hand" if not item["every"] else item["cadence"]
    return Line([Span(f"  {cell(item['repo'], 22)} {cell(item['sweep'], 9)} {cell(cadence, 9)} {cell(last, 16)} {then}".rstrip(), "", ("#sweep", f"{item['repo']}/{item['sweep']}"))])


def backlog(snapshot: dict[str, Any], skipped: dict[str, str], started: Callable[[str, str], bool], width: int = 120, place: Callable[[str, str], int] = lambda repo, key: 0, keep: str = "", preparing: dict[str, Run] | None = None, asking: Callable[[Run], bool] = lambda run: heading(run) == "Needs you") -> list[Line]:
    """One list, the queue first. A queued work item keeps its number in the whole queue under a filter."""
    repos = snapshot.get("repos", {})
    if not repos:
        return [plain("Nothing saved yet. Press r, or wait for the next tick.")]
    limited = any("rate limit" in r["error"] for r in repos.values())
    lines = [plain(LIMITED, "yellow")] if limited else [plain(f"{repo}: couldn't update: {first_line(r['error'])}", "red") for repo, r in repos.items() if r["error"]]
    found: dict[str, list[tuple[str, dict[str, Any]]]] = {column: [] for column in reversed(COLUMNS)}
    for repo, r in repos.items():
        items = [i for i in r["items"] if not started(repo, i["key"])]
        for item in sorted(items, key=lambda i: place(repo, i["key"]) if i["column"] == "queued" else 0):
            found[item["column"]].append((f"{repo}/{item['key']}", item))
    found["queued"].sort(key=lambda pair: not pair[1].get("priority"))  # a priority work item in any repo starts before the rest
    numbered = {column: [(n if column == "queued" else 0, work_item, item) for n, (work_item, item) in enumerate(pairs, 1) if keep.lower() in f"{work_item} {item['title']}".lower()] for column, pairs in found.items()}
    shown = [row for rows in numbered.values() for row in rows]
    sizes = max((len(str(n)) for n, _, _ in shown if n), default=0), min(max((columns(work_item) for _, work_item, _ in shown), default=0), KEY_WIDTH)
    for column, rows in numbered.items():
        lines.append(rule(f"{'Next, in order' if column == 'queued' else column.title()} {len(rows)}", width))
        for n, work_item, item in rows:
            lines.append(work_item_row(n, work_item, item, skipped.get(work_item, ""), (preparing or {}).get(work_item), asking, sizes, width))
        lines.append(plain())
    return lines


def work_item_cell(work_item: str, width: int) -> str:
    """A long repo name gives way before the work item's number. A key as long as a title is cut at its end."""
    repo, _, key = work_item.partition("/")
    room = width - 1 - columns(key)
    return cell(f"{cell(repo, room)}/{key}" if 1 < room < columns(repo) else work_item, width)


def work_item_row(number: int, work_item: str, item: dict[str, Any], skip: str, talk: Run | None, asking: Callable[[Run], bool], sizes: tuple[int, int], width: int) -> Line:
    """The title and its note give way, so the number, size and risk stay. A work item being prepared opens its run, where the talk is answered."""
    ref = (talk.repo, talk.key) if talk else ("#work-item", work_item)
    title = clean(item["title"])
    note = clean("".join([f"  {doing(talk)}" if talk else "", f"  skipped: {skip}" if skip else ""]))
    lead = f" {number or '':>{sizes[0]}}  " if sizes[0] else "  "
    rated = f"  {cell(item.get('size', ''), 1)}  {cell(item.get('risk', ''), 6)}"
    room = max(width - 2 - len(lead) - sizes[1] - 2 - len(rated), 1)
    title = cell(title, min(columns(title), room - min(columns(note), NOTE_WIDTH, room // 2)))
    tone = "yellow" if skip or talk and asking(talk) else "dim"
    return Line([Span(lead, "dim", ref), Span(work_item_cell(work_item, sizes[1]) + "  ", "dim", ref), Span(title, "", ref), Span(cell(note, room - columns(title)), tone, ref), Span(rated, "", ref)])


def work_item_view(work_item: str, item: dict[str, Any], skipped: dict[str, str], width: int) -> list[Line]:
    """A row on the Backlog, opened: enough to decide whether to prepare it now."""
    lines = [*wrapped(f"{work_item}  {item['title']}", width, "bold"), *wrapped(f"Work item: {item['url']}", width), Line([Span(f" {item['column']} ", f"on-{COLUMN_COLOURS[item['column']]}")])]
    lines += wrapped(f"Skipped: {skipped[work_item]}", width, "yellow") if work_item in skipped else []
    steps = {"new": "p asks its size first, then starts any talk it needs, with the agent beside you.", "designed": "Q queues it. p starts a talk about its place in the queue.", "queued": "It's queued, so delivery picks it up in turn. p asks again if you want to change it."}
    step = steps.get(item["column"], "p starts the next Prepare talk on it, with the agent beside you.")
    return [*lines, plain(), Line([Span("▌ Next", "yellow")]), *(plain("  " + part.text) for part in wrapped(step, width - 2))]


def facts(pr: dict[str, Any]) -> str:
    checks = {"": "no CI", "SUCCESS": "CI green", "FAILURE": "CI failing", "ERROR": "CI failing", "PENDING": "CI running"}.get(pr["checks"], "")
    threads = f"{pr['threads']} thread(s)" if pr["threads"] else ""
    first = f"reviewed by {', '.join(pr['beaten'])}" if pr["beaten"] else ""
    return "  ".join(part for part in ("asked in chat" if pr.get("chat") else "", first, threads, checks) if part)


def pr_style(pr: dict[str, Any]) -> str:
    if pr["move"] == "done":
        return "dim"
    return "yellow" if pr["move"] == "you" else "others"


def live(run: Run | None) -> bool:
    """A run says where a PR has got to while it's working or waiting on you. After that, GitHub does."""
    return run is not None and (run.stands != "finished" or run.with_you)


def pull_group(pr: dict[str, Any], run: Run | None) -> str:
    if not live(run):
        return MOVES[pr["move"]]
    return "With agents" if run.stands == "working" and not run.your_turn else "Needs you"


def pull_rank(pr: dict[str, Any], run: Run | None) -> tuple[int, str]:
    """Oldest first within a status, so nothing sinks."""
    word = pull_status(pr, run)[0]
    return rank(word, run), pr["updated"]


def run_for(runs: list[Run], ref: tuple[str, str] | None) -> Run | None:
    """The run behind a row, whose question it has and which its keys act on. On a PR, what's working on it now comes before the delivery that made it."""
    found = [r for r in runs if ref in ((r.repo, r.key), ("#pr", r.pr))]
    return next((r for r in found if r.on_a_pr and not r.landed), found[0] if found else None)


def pr_rows(runs: list[Run], items: list[dict[str, Any]], reviewable: Callable[[Run], bool]) -> list[dict[str, Any]]:
    """A draft from delivery is still your review, on Delivery, until you let it go. A draft you opened yourself shows here, as nowhere else would. Other drafts aren't in review, but a run on a PR shows nowhere else."""
    drafts, on = {r.pr for r in runs if reviewable(r)}, {}
    for r in runs:  # by PR, so each PR isn't a scan of all the runs
        on.setdefault(r.pr, []).append(r)
    return [p for p in items if ((run := run_for(on.get(p["url"], []), ("#pr", p["url"]))) and run.on_a_pr and live(run)) or (p["url"] not in drafts and (p["state"] != "draft" or (p["mine"] and not run)))]


class Waiting(NamedTuple):
    ref: tuple[str, str]
    name: str
    label: str
    since: str  # when it started waiting on you
    tab: str
    repo: str


DONE = "Done lately"
MERGES_ITSELF, HELD = "Merging by itself", "On hold"  # what waits on you in the run files, and yet not now: features/land.md and features/hold.md
LIVE_GROUPS = ("Needs you", MERGES_ITSELF, HELD, "With agents", "With people", "Snoozed")
LISTED = ("Needs you", MERGES_ITSELF, HELD, "Snoozed")  # what `needs-you` lists, as you asked for the full list
TICKS_STOPPED = 900  # seconds with no tick, after which a draft it would merge is yours again
HELPER = re.compile(r"^([a-z]+)-")


def home(run: Run, pr: dict[str, Any] | None = None) -> str:
    """The one tab a run lives on. A run on someone's PR is Review's, and what workshop has seen merge is Operate's. A delivery moves to Review once its PR has left draft, as the run says or GitHub does."""
    if run.preparing:
        return "Backlog"
    if run.on_a_pr:
        return "Review"
    return "Operate" if run.operating else "Review" if run.opened or (pr and pr["state"] != "draft") else "Delivery"


def helper_name(run: Run) -> str:
    """`reply`, `ci`, `conflict` or `rev`: what a run on a work item's PR is called."""
    return found[1] if (found := HELPER.match(run.key)) else run.key


def change_of(run: Run) -> str:
    """What a snooze until it changes is taken on: a new status, step or reason ends it."""
    return f"{run.stands}|{run.current['id'] if run.current else ''}|{run.reason}"


def order_of(group: list[Run]) -> list[str]:
    return [f"after {r.below}" for r in group if r.below][:1] + ["merge order" for r in group if r.merge_after][:1]


def claim(run: Run) -> tuple[int, int, bool]:
    """Which run of a row gives it its word: one waiting on you first, then one at work, and the one closest to done. Of two that wait on you alike, a helper goes before its work item."""
    asks = heading(run) == "Needs you"
    return (0 if asks else 1 if run.stands == "working" else 2, rank(doing(run), run), asks and not run.on_a_pr)


@dataclass
class Landing:
    """What the tick saved of the merges it makes, by PR URL, and whether the config lets it merge a run's PR."""

    merging: dict[str, Any] = field(default_factory=dict)
    dropped: dict[str, Any] = field(default_factory=dict)
    cancelled: dict[str, Any] = field(default_factory=dict)
    marks: dict[str, Any] = field(default_factory=dict)
    landed: dict[str, Any] = field(default_factory=dict)
    verdicts: dict[str, Any] = field(default_factory=dict)
    repos: Collection[str] = ()
    allows: Callable[[Run], bool] = lambda run: False

    @cached_property
    def given(self) -> dict[str, str]:
        """Each run whose listed PRs have your go, with one that still waits."""
        return {entry["run"]: url for url, entry in self.merging.items() if entry.get("run")}

    def entry(self, url: str) -> dict[str, Any] | None:
        """The waiting merge that takes this PR, alone or in a stack."""
        return next((entry for top, entry in self.merging.items() if url == top or url in entry.get("stack", {})), None)

    def refused(self, url: str) -> str:
        """Why the last tick left the merge of a PR to a person, or nothing."""
        verdict = self.verdicts.get("prs", {}).get(url, {})
        return verdict["why"] if verdict.get("kind") in ("leave", "refuse") else ""

    def left(self, url: str) -> str:
        """Why a PR that has left draft gets no merge until you give a go, or nothing. One the tick never marked ready is with people."""
        why = self.refused(url) if self.marks.get(url, {}).get("ready") else ""
        if entry := self.entry(url):
            return why if entry.get("tick") else ""
        if url in self.dropped:
            return self.dropped[url]["why"]
        return "" if url in self.landed else self.cancelled.get(url, "") or why

    def waits_for(self, url: str, work_item: Run | None, since: str, now: float) -> str:
        """What the merge of a PR waits for where workshop makes it, or nothing where it's a person's to make."""
        verdict = self.verdicts.get("prs", {}).get(url)
        later = verdict["why"] if verdict and verdict["kind"] in ("wait", "held") else ""
        entry = self.entry(url)
        if work_item and (entry is None or entry.get("tick") or entry.get("lead")) and not self.allows(work_item):  # no go of yours covers it
            return ""
        if entry:
            if entry.get("tick") and self.refused(url):
                return ""
            if later and entry.get("tick"):
                return later
            if entry.get("fixing") and not entry.get("fixed"):
                return f"{entry['fixing']} is at work on it"
            settling = entry.get("ready") and not entry.get("fixed") and now - entry["since"] < CI_SETTLE
            return "it left draft and waits for checks to start" if settling else "its checks haven't finished"
        if url in self.dropped or url in self.cancelled or work_item is None or work_item.held:
            return ""
        if not (work_item.with_you or self.marks.get(url, {}).get("ready")):
            return ""
        ticked = self.verdicts.get("at", 0)
        if now - (ticked if verdict or not since else max(ticked, stamp(since))) > TICKS_STOPPED:
            return ""
        return later if verdict else "the tick hasn't looked at it yet"


@dataclass
class Row:
    """One thing on the board, once: a PR, a run, or a work item with the runs on its PR folded under it."""

    ref: tuple[str, str]  # what a click selects
    key: str  # what a snooze is kept under
    tab: str
    group: str
    run: Run | None  # where the row takes its word and its detail
    pr: dict[str, Any] | None = None
    word: str = ""
    since: str = ""
    order: str = ""
    change: str = ""
    at: float = float("-inf")  # when it settled
    people: list[Run] = field(default_factory=list)  # the runs in it that haven't settled
    owner: Run | None = None
    red: dict[str, Any] | None = None  # the merge whose CI on its base failed
    held: str = ""  # what holds the merge of your PR
    asking: list[Run] = field(default_factory=list)  # the runs in it that wait on you now
    why: str = ""  # what its merge waits for, or the reason of its hold
    asked: Any = None  # its decision on the list of `workshop needs-you`

    @property
    def url(self) -> str:
        return self.key if self.red or self.pr else self.run.pr if self.run else ""


def red_merges(records: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """By PR URL, the last red merge on each base, which is the one to name."""
    oldest_first = sorted(records.items(), key=lambda found: found[1]["at"])
    return dict({(entry["slug"], entry["branch"]): (url, entry) for url, entry in oldest_first if entry["red"]}.values())


def red_name(url: str, entry: dict[str, Any]) -> str:
    return f"{entry['repo']}#{url.rsplit('/', 1)[-1]}"


def red_advice(entry: dict[str, Any]) -> str:
    return f"CI on {entry['branch']} failed after this merge: {', '.join(entry['red'])}. No more PRs merge into {entry['branch']}. Rerun the check, or merge a fix whose branch has this commit and passed the check. For a check that runs on {entry['branch']} alone, rerun it there or merge on GitHub. A skipped check lifts nothing. A renamed check needs a hand fix: remove this merge from base-merges.json."


class Standing:
    """Everything the board says about what waits on you, worked out once from the run files, the log and the PR snapshot, so the tabs, the counts, the reminders and the sidebar can't disagree."""

    def __init__(self, runs: list[Run], items: list[dict[str, Any]], reviewable: Callable[[Run], bool], events: list[dict[str, Any]], now: float = 0.0, hold: Hold | None = None, hours: float = DONE_HOURS, operate: float = OPERATE_HOURS, whole: bool = False, rows: bool = True, last: dict[tuple[str, str], str] | None = None, bases: dict[str, Any] | None = None, admin: Callable[[str], bool] = lambda url: True, landing: Landing | None = None) -> None:
        """`whole` takes `items` as the PRs to list, as a caller has already chosen them. Without `rows` it only works out what has settled. `last` is `moved_at(events)`, for a caller that has it already."""
        self.now, self.hold, self.last, self.whole = now, hold or Hold(), moved_at(events) if last is None else last, whole
        self.events, self.admin, self.landing = events, admin, landing or Landing()
        self.runs = runs
        self.window = {"Operate": operate} | {tab: hours for tab in ("Backlog", "Delivery", "Review")}
        self.prs = {p["url"]: p for p in items}
        self.settled: dict[tuple[str, str], float] = {}
        self.fresh: dict[str, float] = {}  # settled just now, to keep
        self.lapsed: set[str] = set()  # kept as settled, but the run has moved on
        self.woke: set[str] = set()  # snoozes that have ended
        for run in runs:
            self.settle(run, hours)
        listed = {p["url"] for p in (items if whole else pr_rows(runs, items, reviewable))} if rows else set()
        self.rows = [self.red_row(url, entry) for url, entry in red_merges(bases or {}).items()] + self.build(runs, items, listed) if rows else []  # first, as row_of takes the first of a ref

    @classmethod
    def of(cls, store: Store, reviewable: Callable[[Run], bool], now: float, hours: float = DONE_HOURS, landing: Landing | None = None) -> "Standing":
        """From the files alone, as `needs-you`, the reminders and the sidebar read it."""
        return cls(store.all(), read_state(store, SNAPSHOT).get("prs", {}).get("items", []), reviewable, store.history(), now, settle.load(store), hours, bases=read_state(store, BASES), landing=landing)

    @classmethod
    def settled_in(cls, store: Store, now: float, hours: float = DONE_HOURS) -> set[tuple[str, str]]:
        """Only which runs have settled, for the count of what waits on you."""
        return set(cls(store.all(), read_state(store, SNAPSHOT).get("prs", {}).get("items", []), lambda run: False, store.history(), now, settle.load(store), hours, rows=False).settled)

    def keep(self, store: Store) -> None:
        """What it found settled stays settled, and a snooze that has ended or a settle that has lapsed goes."""
        settle.keep_settled(store, self.fresh)
        settle.forget(store, self.lapsed, self.woke)

    @cached_property
    def stops(self) -> dict[tuple[str, str], float]:
        return stopped_at(self.events)

    def settle(self, run: Run, hours: float) -> None:
        ref, key = (run.repo, run.key), f"{run.repo}/{run.key}"
        if key in self.hold.settled:
            if run.stands == "working" or (run.merged_by and not run.outcome) or self.stopped_anew(run, self.hold.settled[key]):
                self.lapsed.add(key)
            else:
                self.settled[ref] = self.hold.settled[key]
        elif run.landed:
            if ref in self.last:
                self.settled[ref] = stamp(self.last[ref])
            else:
                self.settled[ref] = float("-inf")
        elif self.stale(run) or self.quiet(run, hours):
            self.settled[ref] = self.fresh[key] = max(self.now, self.stops.get(ref, float("-inf")) + 1)  # past a stop of this same second: docs/reference/board.md

    def stopped_anew(self, run: Run, settled: float) -> bool:
        """Stopped since it settled. Stops are logged to the whole second, so one in the same second counts."""
        if run.stands not in ("stop", "wait") or run.landed or self.stale(run):
            return False
        return self.stops.get((run.repo, run.key), float("-inf")) >= int(settled)

    def stale(self, run: Run) -> bool:
        """An ask on a PR that merged without workshop handling it: a helper's, or a delivery's that never saw the merge."""
        pr = self.prs.get(run.pr)
        return bool(pr and pr["state"] == "merged" and not run.merged_by and not run.found_late and not run.operating and not run.preparing and run.stands != "working")

    def quiet(self, run: Run, hours: float) -> bool:
        """Done, with no open PR, and nothing new for `hours`. What waits on a person never goes this way."""
        pr, last = self.prs.get(run.pr), self.last.get((run.repo, run.key))
        waits = run.with_you or run.on_data or run.deployed == "preprod" or bool(pr and pr["move"] != "done")
        return run.stands == "finished" and not waits and not run.preparing and last is not None and self.now - stamp(last) >= hours * 3600

    def build(self, runs: list[Run], items: list[dict[str, Any]], listed: set[str]) -> list[Row]:
        grouped: dict[str, list[Run]] = {}
        for run in runs:
            if run.pr and not run.preparing and not run.sweeping:
                grouped.setdefault(run.pr, []).append(run)
        rows: list[Row] = []
        done: set[str] = set()
        for run in runs:
            if run.pr not in grouped:
                rows.append(self.row(home(run), [run], run, None))
            elif run.pr not in done:
                done.add(run.pr)
                rows += self.of_pr(run.pr, grouped[run.pr], listed)
        return rows + [self.row("Review", [], None, p) for p in items if p["url"] in listed and p["url"] not in grouped]

    def of_pr(self, url: str, group: list[Run], listed: set[str]) -> list[Row]:
        """A PR's runs share one row: the work item's, with the runs on its PR folded in, or the PR's own where nothing delivers it."""
        deliveries = [r for r in group if not r.on_a_pr]
        owner = deliveries[0] if deliveries else None
        tab = home(owner, self.prs.get(url)) if owner else "Review"
        pr = self.prs[url] if url in listed and (tab == "Review" or self.whole) else None
        first = self.row(tab, [owner, *(r for r in group if r.on_a_pr)] if owner else group, owner or group[0], pr)
        return [first, *(self.row(home(r, self.prs.get(url)), [r], r, None) for r in deliveries[1:])]

    def row(self, tab: str, group: list[Run], owner: Run | None, pr: dict[str, Any] | None) -> Row:
        live = [r for r in group if (r.repo, r.key) not in self.settled]
        url, work_item = pr["url"] if pr else owner.pr if owner else "", owner if owner in live and owner.stands == "finished" and not owner.on_a_pr else None
        waits = self.landing.waits_for(url, work_item, self.last.get((work_item.repo, work_item.key), "") if work_item else "", self.now) if url else ""
        asking = [r for r in live if heading(r) == "Needs you" and not r.hold_reason and name(r) not in self.landing.given and not (waits and r is work_item)]
        focus = min(asking or live, key=claim) if live else None
        key = pr["url"] if pr else f"{owner.repo}/{owner.key}" if owner else ""
        saved = pr or self.prs.get(owner.pr if owner else "") or {}
        merged = saved.get("state") == "merged"
        if pr:
            named = pull_group(pr, focus)
            word, since, order = pull_status(pr, focus)[0], pr.get("since") or pr["updated"], pr["updated"]
            change = f"{pr['state']}|{pr['head']}" + (f"|{change_of(focus)}" if focus else "")
        else:
            shown = focus or owner
            named = heading(focus) if focus else DONE
            word = doing(focus) if focus else doing(owner) if owner.landed else "merged" if merged else "done"
            since = self.last.get((shown.repo, shown.key), "") if shown else ""
            order, change = since, change_of(shown) if shown else ""
        at = max((self.settled[(r.repo, r.key)] for r in group if (r.repo, r.key) in self.settled), default=float("-inf"))
        if named == DONE and pr:
            at = max(at, stamp(pr["updated"]))
        why = ""
        if named in ("Needs you", "With people") and not asking:
            given = next((self.landing.given[name(r)] for r in live if name(r) in self.landing.given), "")
            if reason := next((r.hold_reason for r in live if r.hold_reason and (r is owner or heading(r) == "Needs you")), ""):
                named, why = HELD, reason
            elif waits or given:
                named, why = MERGES_ITSELF, waits or f"the merge of #{number_of(given)}"
            elif self.landing.left(url) and (url in self.landing.dropped or saved.get("move") != "done" and not any(r.merged_by for r in group)):
                named, word = "Needs you", word if named == "Needs you" else "merge"
            elif url in self.landing.landed and named == "Needs you" and pr:  # merged since the last refresh
                named, word, at = DONE, "merged", stamp(pr["updated"])
        if named == "Needs you" and key in self.hold.snoozed:
            if asleep(self.hold.snoozed[key], change, self.now):
                named = "Snoozed"
            else:
                self.woke.add(key)
        held = self.holds(saved, group) if named != DONE else ""
        if named == MERGES_ITSELF:
            said = [*(["checks red"] if saved.get("checks") in FAILING else []), *order_of(group)]
            held, why = "", ", ".join(said) or why
        return Row(("#pr", key) if pr else ((focus or owner).repo, (focus or owner).key), key, tab, named, focus if pr else focus or owner, pr, word, since, order, change, at, live, owner, held=held, asking=asking if named == "Needs you" else [], why=why)

    def holds(self, pr: dict[str, Any], group: list[Run]) -> str:
        """What holds a merge of your PR, as far as the saved state has it."""
        if not pr.get("mine") or pr["state"] in ("merged", "closed"):
            return ""
        found = [checks_hold(pr)]
        if count := pr.get("threads", 0):
            found.append(f"{count} open thread{'s' * (count > 1)}")
        if pr["state"] == "draft" and "APPROVED" not in pr.get("reviews", {}).values() and not self.admin(pr["url"]):
            found.append("no approval")
        return ", ".join(filter(None, [*found, *order_of(group)]))

    def red_row(self, url: str, entry: dict[str, Any]) -> Row:
        group = "Needs you"
        if url in self.hold.snoozed:
            if asleep(self.hold.snoozed[url], entry["commit"], self.now):
                group = "Snoozed"
            else:
                self.woke.add(url)
        since = datetime.fromtimestamp(entry["red_at"], UTC).isoformat()
        return Row(("#pr", url), url, "Operate", group, None, None, "fix", since, since, entry["commit"], red=entry)

    def asking(self, run: Run) -> bool:
        return any((r.repo, r.key) == (run.repo, run.key) for row in self.rows for r in row.asking)

    def take(self, found: list[Any]) -> "Standing":
        """Gives each row its decision from the numbered list, and each open question that no run or PR asks a row on Now."""
        runs = {(one.run.repo, one.run.key): one for one in found if one.run}
        urls = {url: one for one in found if not one.run for url in one.names}
        behind: dict[tuple[str, str], list[Run]] = {}
        for run in self.runs:  # by row, so each row isn't a scan of all the runs
            for ref in ((run.repo, run.key), ("#pr", run.pr)):
                behind.setdefault(ref, []).append(run)
        for row in self.rows:
            if row.group in ("Needs you", "Snoozed"):
                run = None if row.red else run_for(behind.get(row.ref, []), row.ref)
                row.asked = runs.get((run.repo, run.key)) if run else None
                if not row.asked and not live(run):
                    row.asked = urls.get(row.url)  # of the PR, never of another run: features/question_first.md
        for one in (one for one in found if one.kind in ("lead", "queue")):
            entry = self.hold.snoozed.get(one.ident)
            aside = bool(entry) and asleep(entry, one.ident, self.now)
            if entry and not aside:
                self.woke.add(one.ident)
            self.rows.append(Row(("#ask", one.ident), one.ident, "Now", "Snoozed" if aside else "Needs you", None, None, "ask", one.since, one.since, one.ident, asked=one))
        return self

    def asks(self) -> list[Row]:
        return [row for row in self.rows if row.group == "Needs you"]

    def row_of(self, ref: tuple[str, str] | None) -> Row | None:
        return next((row for row in self.rows if row.ref == ref), None)

    def on(self, tab: str | None = None) -> dict[str, list[Row]]:
        """A tab's rows by heading, each in the order to clear it. Done lately holds what settled within the window."""
        found: dict[str, list[Row]] = {group: [] for group in (*LIVE_GROUPS, DONE)}
        for row in (r for r in self.rows if tab in (None, r.tab)):
            if row.group != DONE or self.now - row.at <= self.window.get(row.tab, DONE_HOURS) * 3600:
                found[row.group].append(row)
        for group in LISTED:
            found[group].sort(key=lambda row: (rank(row.word, row.run), row.order))
        for group in ("With agents", "With people"):
            found[group].sort(key=lambda row: ORDER.index(row.run.stands) if row.run else 0)
        found[DONE].sort(key=lambda row: row.at, reverse=True)
        return found

    def waiting(self) -> list["Waiting"]:
        red = [Waiting(row.ref, red_name(row.key, row.red), row.word, row.since, row.tab, row.red["repo"]) for row in self.asks() if row.red]
        red += [Waiting(row.ref, row.asked.ref or "Principal", row.word, row.since, row.tab, "") for row in self.asks() if row.ref[0] == "#ask"]
        return red + [Waiting(row.ref, pr_name(row.pr) if row.pr else name(row.run), row.word, row.since, row.tab, row.pr["repo"] if row.pr else row.run.repo) for row in self.asks() if row.pr or row.run]

    def sidebar(self, run: Run) -> str:
        """The word herdr's sidebar gets: today's, while the run waits on you. A run put aside or settled says so, and no other says `held`."""
        ref = (run.repo, run.key)
        if ref in self.settled:
            return "settled"
        mine = [row for row in self.rows if any((p.repo, p.key) == ref for p in row.people)]
        if any(row.group == "Snoozed" for row in mine):
            return "snoozed"
        if mine and heading(run) == "Needs you" and not self.asking(run):
            return "held" if run.hold_reason else "merging"
        return "waiting" if run.label == "held" and not run.your_turn and not self.asking(run) else run.label


def waiting(runs: list[Run], items: list[dict[str, Any]], reviewable: Callable[[Run], bool], events: list[dict[str, Any]], now: float = 0.0, hold: Hold | None = None) -> list[Waiting]:
    """Everything waiting on you. The board's Needs you, its tab dots and the reminders all read this one list, so they never disagree."""
    return Standing(runs, items, reviewable, events, now, hold).waiting()


def full_pile(runs: list[Run], items: list[dict[str, Any]], limit: int, settled: Collection[tuple[str, str]] = ()) -> str:
    """Why no new work starts, if your pile has reached `max_waiting`. Agents make work faster than a person clears it. What's settled isn't in it, and what's snoozed is."""
    waiting = {r.pr or r.key for r in runs if not r.preparing and not r.on_data and (r.repo, r.key) not in settled and (r.stands in ("stop", "wait") or r.with_you)}
    waiting |= {p["url"] for p in items if p["move"] == "you" and p["state"] != "draft"}
    return f"{len(waiting)} waiting on you" if 0 < limit <= len(waiting) else ""


def pr_name(pr: dict[str, Any]) -> str:
    return f"{pr['repo']}#{pr['number']}"


def author(pr: dict[str, Any]) -> str:
    return "you" if pr["mine"] else pr["author"]


def pull_status(pr: dict[str, Any], run: Run | None) -> tuple[str, str]:
    """The same word and colour in the row and the detail."""
    if live(run):
        return doing(run), "yellow" if run.with_you else COLOURS[run.stands]
    if pr["move"] == "you":
        return YOUR_MOVE.get(pr["state"], "respond") if pr["mine"] else "review", pr_style(pr)
    if pr["move"] == "done":
        return "merged" if pr["state"] == "merged" else "closed", pr_style(pr)
    return "waiting", pr_style(pr)


def next_move(pr: dict[str, Any], run: Run | None, advice: str, lost: list[str] | None = None) -> str:
    """The one thing to do next, so nobody has to work it out from the state."""
    if pr["mine"] and pr["state"] == ASK_AGAIN and not (run and run.stands != "finished"):
        return "Your fixes are pushed, but GitHub shows changes requested until it's reviewed again. a asks for another look."
    # Failing CI comes first, as a does that instead.
    if pr["mine"] and lost and pr["checks"] not in FAILING and not (run and run.stands != "finished"):
        whose = f"{lost[0]}'s approval" if len(lost) == 1 else f"the approvals of {', '.join(lost)}"
        return f"A push took away {whose}. a asks them to review again."
    if run and run.stands == "working":
        return "An agent is on it. This moves to Needs you when it's done."
    if run and run.stands != "finished":
        return ""  # what's stopped it says what it needs
    if run and run.reviewing and run.with_you:
        return f"{advice}. g opens it in hunk, beside the agent, so you can ask it anything. prefix+shift+u there posts what you keep.".removeprefix(". ")
    if run and run.with_you:
        return "Check the fix and the replies below. g opens the fix in hunk, beside the agent: tell it what to change. prefix+shift+u there pushes the fix and sends the replies."
    if pr["mine"] and pr["state"] == "checks failing":
        return "CI is failing. a has an agent find out why and fix it, for you to check before it's pushed."
    if pr["mine"] and pr["state"] in RESPOND:
        return "a has an agent draft the fixes and replies, for you to check."
    if pr["mine"] and pr["state"] == "approved":
        return "It's approved, so it's ready to merge."
    if pr["mine"] and pr["state"] == "ready to merge":
        return "Nobody has to review it, so it's ready to merge."
    if pr["move"] == "you" and not pr["mine"] and pr["state"] != "draft":
        return "a starts the AI review: a brief to read first, then notes on the diff to keep or drop, with the reviewer beside you."
    return ""


def drafted(replies: list[dict[str, Any]], width: int) -> list[Line]:
    """What will go out, while it can still be changed."""
    lines = [plain(), Line([Span("▌ Replies to post", "yellow")])] if replies else []
    for reply in replies:
        lines += [*wrapped(f"  On {reply.get('about') or reply['comment'] or 'the PR'}" + (", with the commit" if reply.get("fixed") else ""), width, "dim"), *(plain("    " + part.text) for part in wrapped(reply["reply"], width - 4))]
    return lines


def watch_notes(pushed: list[dict[str, Any]], width: int) -> list[Line]:
    """What a fix pushed to the PR, newest first, with how to take each push back."""
    lines = []
    for e in reversed(pushed):
        what = "a conflict fix, merging the base" if e["issue"] == "conflict" else "a CI fix"
        lines += wrapped(f"  {e['at'][:16].replace('T', ' ')} UTC: pushed {what}, {e['commit'][:12]}. To undo it:", width)
        lines += [plain(f"    {command}") for command in e["undo"]] or [plain("    Revert it by hand: the branch's earlier head isn't known.", "dim")]
    return lines


def pull_story(pr: dict[str, Any], run: Run | None, advice: str, handover: str, stopped: str, workflow: list[Line], width: int, replies: list[dict[str, Any]] | None = None, watched: list[Line] | None = None, lost: list[str] | None = None) -> list[Line]:
    """What a person needs to move on a PR, in the order they need it."""
    lines = [plain(), Line([Span("▌ Next", "yellow")]), *(plain("  " + part.text) for part in wrapped(step, width - 2))] if (step := next_move(pr, run, advice, lost)) else []
    lines += [plain(), *needs_you(run, stopped, width)] if run and run.stands in ("stop", "wait") else []
    lines += drafted(replies or [], width) + briefing(handover, width) + ([plain(), rule("Watch", width), *watched] if watched else [])
    return lines + ([plain(), rule("Workflow", width), *workflow] if workflow else [])


def pulls(snapshot: dict[str, Any], width: int = 120, linked: Callable[[dict[str, Any]], Run | None] = lambda pr: None, now: float = 0.0, work: Work = WORK, keep_hours: float = DONE_HOURS, standing: "Standing | None" = None, expanded: bool = False, title: Callable[[Run], str] = lambda run: "", ci: Callable[[str], str] = lambda url: "") -> list[Line]:
    found = snapshot.get("prs")
    if not found:
        return [plain("Nothing saved yet. Press r, or wait for the next tick.")]
    limited = "rate limit" in found["error"]
    lines = [plain(LIMITED, "yellow")] if limited else [plain(f"Couldn't update: {first_line(found['error'])}", "red")] if found["error"] else []
    given = standing is not None
    if standing is None:
        runs = list({id(run): run for p in found["items"] if (run := linked(p))}.values())
        standing = Standing(runs, found["items"], lambda r: False, [], now, hours=keep_hours, operate=keep_hours, whole=True)
    return [*lines, *tab_rows(standing.on("Review" if given else None), title, ci, width, now, work, expanded)]


def since(at: str, now: float) -> str:
    return ago(max(now - stamp(at), 0)) if at else ""


@dataclass
class Item:
    """One row of the Now tab: a PR or a run, in the same columns."""

    place: tuple[int, str]
    owner: str  # the colour of its tab symbol
    status: tuple[str, str]
    name: str
    title: str
    who: str
    stamp: str
    dot: Span
    kind: str = "Review"
    run: Run | None = None
    pr: dict[str, Any] | None = None
    waiting: bool = False  # on you, so its age turns amber then red
    tone: str = ""  # the title's colour: yellow when someone reviewed first, or a sweep left something alone
    number: int = 0  # of its decision
    why: str = ""  # said before the title where the who column has gone
    asked: str = ""


def pull_item(pr: dict[str, Any], run: Run | None) -> Item:
    waiting = pull_group(pr, run) == "Needs you"
    stamp = pr.get("since") or pr["updated"] if waiting else pr["updated"]
    return Item(pull_rank(pr, run), OWNER[pr["mine"]], pull_status(pr, run), pr_name(pr), pr["title"], author(pr), stamp, Span("●", CI_DOTS.get(pr["checks"], "dim")), pr=pr, waiting=waiting, tone="yellow" if pr["beaten"] else "")


def run_item(run: Run, title: str, stamp: str, checks: str = "", kind: str = "", word: str = "") -> Item:
    """`word` is what a settled run says, as what it waited on has gone."""
    colour = "dim" if run.landed or word else "yellow" if run.with_you or run.your_turn else COLOURS[run.stands]
    dot = Span("●", CI_DOTS.get(checks, "dim")) if run.pr else Span(" ")
    if run.left_alone:
        title += f", left {len(run.left_alone)} alone"
    return Item((rank(word or doing(run), run), stamp), OWNER[True], (word or doing(run), colour), name(run), title, "you" if run.with_you or doing(run) == "waiting" and run.pr else "" if run.stands == "finished" else step_id(run), stamp, dot, kind or home(run), run=run, waiting=heading(run) == "Needs you" and not run.landed and not word, tone="yellow" if run.left_alone else "")


def row_item(row: Row, title: Callable[[Run], str], ci: Callable[[str], str]) -> Item:
    """What waits on you has its number and says what is asked, but a draft keeps its title, as its ask is the same for each. What waits by itself says for what."""
    item, asked = plain_item(row, title, ci), row.asked
    if asked:
        item.number = asked.number
        item.title = item.title if asked.kind == "draft" else before_title(row) + first_line(asked.ask)
    if row.group in (MERGES_ITSELF, HELD):
        item.status, item.who, item.why, item.waiting = ("", ""), row.why, row.why, False
    elif row.word == "merge" and item.status[0] != row.word:  # your go was dropped on a PR that waits with people
        item.status, item.waiting = (row.word, "yellow"), True
    return item


def folded(row: Row) -> list[str]:
    return [helper_name(r) for r in row.people if row.owner and r is not row.owner and r.on_a_pr and not row.owner.on_a_pr]


def before_title(row: Row) -> str:
    """What holds the merge, and the helpers folded under the work item."""
    return (f"({row.held}) " if row.held else "") + (f"[{', '.join(folded(row))}] " if folded(row) else "")


def plain_item(row: Row, title: Callable[[Run], str], ci: Callable[[str], str]) -> Item:
    """A row as the one row shape. A work item with runs folded under it says which, by their names, and shows the work item's own title."""
    if row.ref[0] == "#ask":
        return Item((rank(row.word), row.since), OWNER[True], (row.word, "yellow"), row.asked.ref or "Principal", "", "you", row.since, Span(" "), row.tab, waiting=True, asked=row.key)
    if row.red:
        said = f"{row.red['branch']} is red: {', '.join(row.red['red'])} failed"
        return Item((rank(row.word), row.since), OWNER[True], (row.word, "red"), red_name(row.key, row.red), said, "you", row.since, Span("●", "red"), row.tab, pr={"url": row.key}, waiting=True)
    prefix = before_title(row)
    work_item = row.owner if row.owner and not row.owner.on_a_pr else None
    if row.pr:
        item = pull_item(row.pr, row.run)
        item.name = row_name(work_item) if work_item else item.name
        item.title, item.kind = prefix + item.title, row.tab
        return item
    run = row.run
    item = run_item(run, prefix + title(row.owner if folded(row) and row.owner else run), row.since, ci(run.pr), row.tab, row.word if row.group == DONE and not run.landed else "")
    item.name = row_name(work_item or run)
    return item


def stale(at: str, now: float, work: Work = WORK) -> str:
    """Amber after an hour waiting on you, red after a working day."""
    waited = working(stamp(at), now, work) if at else 0
    day = sum(end - start for start, end in work.values()) * 3600 / len(work) if work else float("inf")  # the average of your days
    return "red" if waited >= day else "yellow" if waited >= STALE_AMBER else "dim"


def item_row(item: Item, sizes: tuple[int, int, int], width: int, now: float, work: Work = WORK) -> Line:
    """The one row shape, on every tab. On a narrow panel the who column goes first, then the title gives way, so the age and CI dot stay."""
    who = sizes[1] if width >= WHO_WIDTH else 0
    number = f" {item.number or '':>{sizes[2]}}" if sizes[2] else ""
    room = width - sizes[0] - who - (25 if who else 24) - len(number)
    title = f"({item.why}) {item.title}" if item.why and not who else item.title
    told = [Span(cell(item.who, who) + " ", item.owner)] if who else []
    age = Span(f"{since(item.stamp, now):>4} ", stale(item.stamp, now, work) if item.waiting else "dim")
    return Line([Span(f"{number} "), Span(SIGNS[item.kind] + " ", item.owner), Span(cell(item.status[0], 10) + " ", item.status[1]), Span(cell(item.name, sizes[0]) + " "), Span(cell(title, max(room, 1)) + " ", item.tone), *told, age, item.dot], item.run, item.pr, asked=item.asked)


def now_view(runs: list[Run], prs: list[dict[str, Any]], linked: Callable[[dict[str, Any]], Run | None], title: Callable[[Run], str], queued: list[tuple[str, str]], events: list[dict[str, Any]], now: float, width: int, ci: Callable[[str], str] = lambda url: "", work: Work = WORK, standing: "Standing | None" = None, expanded: bool = False) -> list[Line]:
    """Everything in one list, in the order to do it, so the board doesn't need reading tab by tab."""
    found = (standing or Standing(runs, prs, lambda r: False, events, now, whole=True)).on()
    lines = tab_rows(found, title, ci, width, now, work, expanded, True)
    if not found["Needs you"]:
        lines = [plain("  Nothing needs you.", "dim"), plain(), *lines]
    if queued:
        lines += [rule(f"Up next {len(queued)}", width), *(plain(f"   {cell(work_item, 22)} {clean(text)}", "dim") for work_item, text in queued[:3]), plain()]
    return lines


def paragraphs(text: str) -> list[str]:
    """The comment's own lines, with each run of blank lines cut to one. Bots write a table as one cell a line."""
    kept: list[str] = []
    for line in (line.strip() for line in text.splitlines()):
        if line or kept and kept[-1]:
            kept.append(line)
    return kept[:-1] if kept and not kept[-1] else kept


def said(who: str, text: str, width: int, style: str = "") -> list[Line]:
    critical = clean(text).strip().lower().startswith("blocking")
    tone = "red" if critical and not style else style
    lines = []
    for n, para in enumerate(paragraphs(text) or [""]):
        lead = f"{who}: " if n == 0 else "  "
        parts = textwrap.wrap(clean(lead + para), max(width - 4, 20), subsequent_indent="  ", break_on_hyphens=False) or [""]
        lines += [plain("    " + part if part else "", tone) for part in parts]
    return lines


def discussion(pr: dict[str, Any], width: int) -> list[Line]:
    """What's been said on GitHub, open threads first. It's from the last poll, and other people's words are only shown."""
    threads, comments, lines = pr.get("discussion", []), pr.get("comments", []), []
    if threads:
        lines += [plain(), rule("Threads", width)]
    for thread in threads:
        style = "dim" if thread["resolved"] else ""
        lines += wrapped(f"  {thread['path']}:{thread['line'] or 'outdated'}" + ("  resolved" if thread["resolved"] else ""), width, "dim")
        lines += [line for note in thread["said"] for line in said(note["who"], note["text"], width, style)]
    if comments:
        lines += [plain(), rule("Comments", width)]
    return lines + [line for n, note in enumerate(comments) for line in [*([plain()] if n else []), *said(note["who"], note["text"], width)]]


def pull(pr: dict[str, Any], width: int = 120, story: list[Line] | None = None, run: Run | None = None) -> list[Line]:
    label, colour = pull_status(pr, run)
    why = REASONS.get(pr["state"], pr["state"])
    beside = "   ".join(part for part in ("" if why == label else why, facts(pr)) if part)
    lines = [*wrapped(f"{pr_name(pr)}  {pr['title']}", width, "bold"), *wrapped(f"PR: {pr['url']}", width), *wrapped(f"Author: {author(pr)}", width)]
    lines += [Line([Span(f" {label} ", block(colour)), Span(f"   {beside}" if beside else "", "dim")])]
    lines += [*(story or []), plain(), rule("Reviews", width)]
    for who, state in pr["reviews"].items():
        mark, tone = REVIEW_MARKS.get(state, ("•", "dim"))
        lines.append(Line([Span(f"  {mark} ", tone), Span(f"{'you' if who == pr.get('me') else who}: {state.lower().replace('_', ' ')}")]))
    lines += [plain(f"  … {who}: asked", "dim") for who in pr["waiting_on"]]
    if not pr["reviews"] and not pr["waiting_on"]:
        lines.append(plain("  None yet", "dim"))
    return lines + discussion(pr, width)


def body(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip() and not line.startswith(("#", "VERDICT:"))]


def needs_you(run: Run, report: str, width: int, suggest: str = "") -> list[Line]:
    """What a person has to settle, in the report's words where it has any, and what the Operator would answer."""
    items = [item for item in section(report, "needs you") if item.strip(" -*.").lower() not in ("nothing", "none")] or [run.reason]
    lines = [Line([Span("▌ Needs you", "red" if run.stands == "stop" else "yellow")])]
    if run.current and run.current["kind"] == "gate":  # the decision needs all of it, here, not a trip to the workspace
        items = [run.reason, "", *(line for line in report.splitlines() if not line.startswith("VERDICT:"))]
    lines += [plain("  " + part.text) for item in items for part in (wrapped(item, width - 2) or [plain()])]
    head = [] if suggest.startswith("The Operator ") else [Line([Span("▌ The Operator suggests", "dim")])]  # the retry line names it, and suggests nothing
    return lines + ([plain(), *head, *(plain("  " + part.text) for part in wrapped(suggest, width - 2))] if suggest else [])


def work_item_context(work_item: str, width: int) -> list[Line]:
    """What the work is for, so a decision doesn't need a trip to the work item."""
    parts = [part.text for line in work_item.partition("\n")[2].splitlines() if line.strip() for part in wrapped(line, width - 4)]
    if not parts:
        return []
    more = [plain("  └ more in work-item.md", "dim")] if len(parts) > WORK_ITEM_LINES else []
    return [plain("  The work item", "dim"), *(plain(f"  │ {text}", "dim") for text in parts[:WORK_ITEM_LINES]), *more, plain()]


def files_name(step: dict[str, Any]) -> str:
    return step.get("output", f"{step['id']}.md")


def files_of(step: dict[str, Any], reports: tuple[str, ...]) -> tuple[str, list[tuple[int, str]]]:
    return versions(files_name(step), reports)


def latest_name(name: str) -> str:
    """The name a file had while it was current: an earlier round's `-<n>`, and a send-back's `stale-<n>.`, taken off."""
    return re.sub(r"^stale-\d+\.|-\d+(?=\.\w+$)", "", name)


def versions(name: str, reports: tuple[str, ...]) -> tuple[str, list[tuple[int, str]]]:
    """A file's latest version, and earlier rounds newest first. The engine renames each one as the next round starts: name-1.md is the first. A send-back renames them all `stale-<n>.`, which are older still."""
    stem, _, suffix = name.rpartition(".")
    shape = rf"(?:stale-(\d+)\.)?{re.escape(stem)}(?:-(\d+))?\.{re.escape(suffix)}"
    found = [(match, path) for path in reports if (match := re.fullmatch(shape, path.rsplit("/", 1)[-1])) and (match[1] or match[2])]
    aged = sorted((float(match[1] or "inf"), float(match[2] or "inf"), path) for match, path in found)
    stale = any(match[1] for match, _ in found)
    rounds = [(at if stale else int(number), path) for at, (_, number, path) in enumerate(aged, 1)]
    latest = next((path for path in reports if path.rsplit("/", 1)[-1] == name), "")
    return latest, rounds[::-1]


def findings(report: str, name: str, width: int, lead: str = "") -> list[Line]:
    items = section(report, "findings") or body(report)
    parts = [part.text for item in items for part in wrapped(item, width)]
    lines = [plain(f"{lead}┌ Findings", "dim"), *(Line([Span(f"{lead}│ ", "dim"), Span(text)]) for text in parts[:FINDINGS])]
    return [*lines, plain(f"{lead}└ more in {name}" if len(parts) > FINDINGS else f"{lead}└", "dim")]


def clock(run: Run, events: list[dict[str, Any]], now: float) -> dict[str, float]:
    """Seconds each step took by the clock over all its rounds, waits included. The engine runs one step at a time, so the time since the last step ended is the next one's."""
    took: dict[str, float] = {}
    last = None
    for e in events:
        at = stamp(e["at"])
        last = at if last is None else last
        if (e["type"] == "step" and e.get("state") == "done") or e["type"] == "overridden":
            took[e["step"]] = took.get(e["step"], 0.0) + at - last
            last = at
    if last is not None and run.current and not completed(run):
        took[run.current["id"]] = took.get(run.current["id"], 0.0) + max(now - last, 0.0)
    return took


def stage_heading(run: Run, stage: str, indexes: list[int], events: list[dict[str, Any]], took: dict[str, float]) -> Line:
    _, style, word = stage_state(run, indexes)
    ids = {run.pipeline["steps"][index]["id"] for index in indexes}
    last = {e["step"]: e.get("verdict", "") for e in events if e["type"] == "step" and e.get("state") == "done" and e.get("step") in ids}
    if word.startswith("done") and any(verdict in BAD_VERDICTS for verdict in last.values()):  # it went on, by design, but a step in it failed
        style, word = "yellow", "done with findings"
    spent = [e for e in events if e["type"] == "spent" and e.get("step") in ids]
    prices = [e["usd"] for e in spent]
    seconds = [took[i] for i in ids if i in took]
    total = "  ".join([*([ago(sum(seconds))] if seconds else []), *([("unpriced" if None in prices else f"${sum(prices):.2f}")] if spent else [])])
    return Line([Span(f" {stage} ", block(style) if style != "dim" else "bold"), Span(f"  {word}", style), Span(f"   {total}" if total else "", "dim")])


def sent_back(seen: list[dict[str, Any]]) -> list[tuple[int, str]]:
    """Each round a later step sent back, and why."""
    found, rounds, why = [], 0, ""
    for e in seen:
        if back := came_back(e):
            why = f"{back['by']} {back['verdict']}"
        elif e["type"] == "step" and e.get("state") == "running":
            rounds += 1
            if why:
                found.append((rounds, why))
                why = ""
    return found


def file_row(lead: list[Span], path: str, room: int, label: str = "") -> Line:
    name = path.rsplit("/", 1)[-1]
    note = FILE_NOTES.get(latest_name(name), "")
    if label == note:
        note = ""
    if any(one.startswith("your ") for one in (label, note)) and in_files(Path(path)):
        label, note = (f"{one.removeprefix('your ')}, some not yours" if one.startswith("your ") else one for one in (label, note))
    return Line([*lead, Span(cell(label, 27)), Span(cell(note, room), "dim"), Span("  "), Span(name, "mine")], path=path)


def branch(staged: bool, in_stage: bool, last: bool) -> str:
    """Where a row hangs: the same tree as herdr's sidebar, so a stage's steps read as one group."""
    if not staged:
        return ""
    return " " + ("  " if not in_stage else "└ " if last else "├ ")


STEP_FILES = {"pr.md": "pr-text", "ci-live.json": "ci", "copilot-replies-posted.json": "copilot", "onto.md": "restack", "security-notes.json": "security", "security-checked.json": "security", "evidence.md": "proof"}  # written by or for that step, beside its report
WORK_ITEM_FILES = ("work-item.md", "answers.md", "context.md")  # all that sits with the work item: the start and what people added
RUN_FILES = (  # written mid-run: they sit with the step running at their last write
    "feedback.md", "ask.md", EDIT_FILE, REFUSED_EDIT, "lead.json", MERGES, MERGE_HEADS, "findings.json", "finding-tests.md", "finding-tests.json", "old-faults.json", "release.md", "sweep.md",
    "acceptance-tests.md", "fix-conflict.md", "proposals-answered.json", CHECKED, "published.md", PLACES, "links.json", "parts.json", "handoffs.json", "settings.local.changed.json",
    "copilot-replies.json", PR_BODY, "fix-pr.json", "follow-up.md",
    "draft.md", "annotations.md", "talk-settings.json", "design-note.md",
)
NEXT_FILES = ("standards.md", "rubric.md", "glossary.md", "rounds.md", "rounds-earlier.md", "rounds.json", "departures.md", "disputed.md")  # written as a prompt is built, before its step logs `running`
EVENT_FILES = {"lead.json": ("lead_left", "lead_answered", "lead_retried"), "answers.md": ("answered",)}  # about the step running when this last happened


def home_step(path: str, run: Run, events: list[dict[str, Any]]) -> int | None:
    """The step that wrote a file with no step of its own, or None for the work item: its own file and what people added."""
    steps = run.pipeline["steps"]
    name = latest_name(path.rsplit("/", 1)[-1])  # an earlier round sits with the latest
    if (wanted := STEP_FILES.get(name)) and (found := [i for i, step in enumerate(steps) if step["id"] == wanted]):
        return found[-1]
    if name in YOUR_REVIEW_FILES and steps:
        return len(steps) - 1
    if name in EVENT_FILES:
        at = max((n for n, e in enumerate(events) if e["type"] in EVENT_FILES[name]), default=-1)
        running = next((e["step"] for e in reversed(events[:at]) if e["type"] == "step" and e.get("state") == "running"), None) if at >= 0 else None
        found = [i for i, step in enumerate(steps) if step["id"] == running]
        return found[-1] if found else min(run.step, len(steps) - 1) if steps else None
    early = name in NEXT_FILES or name.startswith("held-")
    if steps and (early or name in RUN_FILES or name.startswith("premise") or name.endswith("-draft.md")):
        return running_at(Path(path).parent, name, run, events, early)
    return None


def running_at(folder: Path, name: str, run: Run, events: list[dict[str, Any]], early: bool) -> int:
    """The step running when any round of a file was last written, or the next to start for one written `early`. The current step where that's unknown."""
    try:
        written = max((path.stat().st_mtime for path in folder.glob("*") if latest_name(path.name) == name), default=None)
    except OSError:
        written = None
    steps = run.pipeline["steps"]
    starts = [(stamp(e["at"]), e["step"]) for e in events if e["type"] == "step" and e.get("state") == "running"]
    if written is None:
        running = None
    elif early:
        running = next((step for at, step in starts if at >= int(written)), None)  # events hold whole seconds
    else:
        running = next((step for at, step in reversed(starts) if at <= written), None)
    found = [i for i, step in enumerate(steps) if step["id"] == running]
    return found[-1] if found else min(run.step, len(steps) - 1)


def work_item_rows(run: Run, files: list[str], staged: bool, room: int) -> list[Line]:
    """What the run started from. There's no step for it yet, so it leads the timeline. Everything people added sits with it."""
    start = "PR" if run.on_a_pr else "backlog" if run.sweeping else "work item"
    stage = run.pipeline.get("work_item_stage") or (start[0].upper() + start[1:] if staged else "")  # a staged timeline starts under a heading too, so nothing hangs loose
    heading = [Line([Span(f" {stage} ", "on-green"), Span("  done", "green")])] if stage else []
    rows = [file_row([Span(branch(staged, bool(stage), index == len(files) - 1), "dim"), Span("● ", "green")], path, room, FILE_NOTES.get(path.rsplit("/", 1)[-1], path.rsplit("/", 1)[-1]) if index else start) for index, path in enumerate(files)]  # nothing but where it started and what people added gets here
    return [*heading, *rows, plain()] if heading or rows else []


def timeline(run: Run, events: list[dict[str, Any]], reports: tuple[str, ...], width: int, stopped: tuple[str, str] = ("", ""), earlier: bool = False, now: float | None = None, alive: list[Line] | None = None) -> list[Line]:
    steps = run.pipeline["steps"]
    took = clock(run, events, time.time() if now is None else now)
    staged = any(step.get("stage") for step in steps) or bool(run.pipeline.get("work_item_stage"))
    width -= len(branch(staged, True, True))
    room = max(min(28, width - 54), 3)
    alongside = [versions(name, reports) for name in COMPANIONS]
    every = [*(files_of(step, reports) for step in steps), *alongside]
    owned = {path for latest, older in every for path in (latest, *(p for _, p in older))}
    placed: dict[int, list[str]] = {}
    for path in (path for path in reports if path not in owned):
        if (home := home_step(path, run, events)) is not None:
            placed.setdefault(home, []).append(path)
    homed = {path for paths in placed.values() for path in paths}
    loose = [path for path in reports if path not in owned and path not in homed]
    work_item = [path for path in loose if path.rsplit("/", 1)[-1] in WORK_ITEM_FILES]
    lines = work_item_rows(run, sorted(work_item, key=lambda path: not path.endswith("/work-item.md")), staged, room)
    # Only workshop's own prompts and proposing steps are asked for these, so a step of your own after them doesn't take them.
    # security runs after the review and writes none, so it doesn't take the review's either.
    writes_notes = max((index for index, step in enumerate(steps) if step["kind"] == "agent" and (shipped(step.get("prompt", "")) and step["prompt"] != "security.md" or step.get("proposes"))), default=-1)
    groups = stage_groups(steps)
    starts = {indexes[0]: indexes for indexes in groups}
    ends = {indexes[-1] for indexes in groups}
    for index, step in enumerate(steps):
        if step.get("stage") and index in starts:
            lines.append(stage_heading(run, step["stage"], starts[index], events, took))
        hang = branch(staged, bool(step.get("stage")), index in ends)
        under = f"{hang.replace('├', '│').replace('└', ' ')}  "
        seen = [e for e in events if e.get("step") == step["id"]]
        finished = [e for e in seen if e["type"] == "step" and e.get("state") == "done"]
        rounds = len([e for e in seen if e["type"] == "step" and e.get("state") == "running"])
        current = index == run.step and not completed(run)
        mark, style = ("◐", "red" if run.landed == "dropped" else COLOURS[run.stands]) if current else ("●", "green") if index < run.step or done_all(run) or (finished and not run.until) else ("○", "dim")
        verdict = finished[-1].get("verdict", "") if finished else ""
        # Solid: workshop saw the result itself. Hollow: the agent's word. Gates are yours, so unmarked.
        source = "" if verdict in ("", "SKIPPED") else "◆" if step["kind"] in ("command", "proof", "ci") else "◇" if step["kind"] == "agent" else ""
        facts = [f"{rounds}×"] if rounds > 1 else []
        if step["id"] in took:
            facts.append(("waited " if step["kind"] == "gate" else "") + ago(took[step["id"]]))
        latest, older = files_of(step, reports)
        beside = alongside if index == writes_notes else []
        past = sorted([*older, *(found for _, rounds in beside for found in rounds)], key=lambda found: -found[0])
        row = [Span(hang, "dim"), Span(f"{mark} ", style), Span(cell(step["id"], 10), "bold" if current else ""), Span(cell(source, 2), "dim"), Span(cell(verdict, 15), "red" if verdict in BAD_VERDICTS else "dim"), Span(cell("  ".join(facts), room), "dim")]  # the report beats the numbers on a narrow panel
        if latest:
            row += [Span("▸ " if current else "  ", "yellow"), Span(latest.rsplit("/", 1)[-1], "mine")]
        if past and not earlier:
            row += [Span("  "), Span(f" +{len({number for number, _ in past})} older ", "button", f"key:{ord('e')}")]
        lines.append(Line(row, path=latest))
        lines += [Line([Span(under, "dim"), Span(cell(f"round {number}", 10)), Span(f"← {why}", "dim")]) for number, why in sent_back(seen)]
        lines += [file_row([Span(under, "dim")], path, room) for path, _ in beside if path]
        lines += [file_row([Span(under, "dim")], path, room, FILE_NOTES.get(path.rsplit("/", 1)[-1], "")) for path in placed.get(index, []) if earlier or latest_name(path.rsplit("/", 1)[-1]) == path.rsplit("/", 1)[-1]]
        if earlier:
            lines += [file_row([Span(under, "dim")], path, room, f"round {number}") for number, path in past]
        if current and alive:
            lines += [Line([Span(under + "  ", "dim"), *line.spans]) for line in alive]
        if current and stopped[0] == files_name(step):
            lines += findings(stopped[1], stopped[0], width - 4, under)
        if staged and index in ends and index < len(steps) - 1:
            lines.append(plain())
    other = [path for path in loose if path not in work_item]
    if other:
        lines += [plain(), Line([Span(" Other ", "bold")]), *(file_row([Span("  ", "dim")], path, room, FILE_NOTES.get(latest_name(path.rsplit("/", 1)[-1]), "")) for path in other)]
    return lines


QUIET_AGENT = 10 * 60  # seconds with no sign from an agent before its quiet shows in yellow
QUIET_CHECK = 20 * 60  # the same for a CI check stuck in one state


def pulse(kind: str, now: float, changed: float = 0.0, tail: tuple[str, ...] = (), checks: tuple[dict[str, Any], ...] = (), width: int = 120) -> list[Line]:
    """Proof the running step is alive: what changed last, and when."""
    quiet = now - changed if changed else 0.0
    if kind == "command" and changed:
        head = [Line([Span(f"output {ago(quiet)} ago", "yellow" if quiet > QUIET_AGENT else "dim")])]
        return head + [Line([Span(cell(line, width), "dim")]) for line in tail]
    if kind in ("agent", "copilot") and changed:
        said = "agent last active" if kind == "agent" else "asked Copilot"
        return [Line([Span(f"{said} {ago(quiet)} ago", "yellow" if quiet > QUIET_AGENT else "dim")])]
    lines = []
    for check in checks:
        state, held = check["state"], now - check.get("since", now)
        style = "green" if state in ("SUCCESS", "NEUTRAL", "SKIPPED") else "red" if state in FAILED_CHECKS else "yellow" if held > QUIET_CHECK else "dim"
        lines.append(Line([Span(cell(check["name"], 28)), Span(cell(state.lower() or "queued", 12), style), Span(cell(ago(held), 5), "dim"), Span(check.get("link", ""), "mine")]))
    return lines


def document(path: str, text: str, width: int) -> list[Line]:
    lines = [plain(path, "dim"), plain()]
    for line in text.splitlines()[:MAX_LINES]:
        lines += wrapped(line, width) or [plain()]
    return lines


def briefing(handover: str, width: int) -> list[Line]:
    return [plain(), Line([Span("▌ Handover", "green")]), *(plain("  " + part.text) for item in handover.splitlines() for part in wrapped(item, width - 2))] if handover else []


def merging_line(pending: dict[str, Any] | None, width: int) -> list[Line]:
    """A board command's output isn't shown when it works, so this is how you see that M was taken."""
    if not pending:
        return []
    why = "marked ready" if pending.get("ready") else f"brought up to date with {pending['branch']}"
    return wrapped(f"Merging once checks pass at {pending['approved'][:7]}, {why}", width, "yellow")


def drill(run: Run, events: list[dict[str, Any]], title: str, next_action: str, files: str, width: int, reports: tuple[str, ...] = (), stopped: tuple[str, str] = ("", ""), earlier: bool = False, handover: str = "", work_item: str = "", alive: list[Line] | None = None, suggest: str = "", budget: str = "", merging: dict[str, Any] | None = None) -> list[Line]:
    spent = [e for e in events if e["type"] == "spent" and not e.get("scorer")]  # a grade changes nothing a run shows
    prices = [e["usd"] for e in spent]
    total = f"{sum(e['minutes'] for e in spent):.1f} min  " + ("unpriced" if None in prices else f"${sum(prices):.2f}") if spent else ""
    lines = wrapped(f"{name(run)}  {title}", width, "bold")
    lines += wrapped(f"PR: {run.pr}" if run.pr else "", width)
    lines += [Line([Span(f" {doing(run)} ", run_style(run)), Span(f"  at {step_id(run)}" if run.current else ""), Span(f"   {total}", "dim"), Span(f"   {budget}" if budget else "", "dim")])]
    if run.stands in ("stop", "wait"):
        context = work_item_context(work_item, width) if not run.sweeping else []
        head, *rest = needs_you(run, stopped[1], width, suggest)
        lines += [plain(), head, *context, *rest]
    elif run.reason:
        lines += wrapped(run.reason, width, "dim")
    from .features.big_diff import flag  # here, as feature files are imported late

    lines += wrapped(flag(run), width, "yellow")
    lines += wrapped(f"Held: {run.held}" if run.held else "", width, "yellow")
    lines += [line for note in hidden_notes(events) for line in wrapped(f"Hidden tests: {note}", width, "yellow")]
    lines += wrapped(f"Merge only after: {run.merge_after}" if run.merge_after else "", width, "yellow")
    lines += merging_line(merging, width)
    lines += [line for seen in run.noticed for line in wrapped(f"Since you started: {seen}", width, "yellow")]
    lines += [line for left in run.left_alone for line in wrapped(f"Left alone: {left}", width, "yellow")]
    lines += briefing(handover, width)
    lines += wrapped(f"Then: {next_action}" if next_action else "", width, "dim")
    return [*lines, plain(), rule("Workflow", width), *timeline(run, events, reports, width, ("", "") if run.current and run.current["kind"] == "gate" else stopped, earlier, alive=alive), *wrapped(f"Files: {files}", width, "dim"), plain(), rule("Log", width), *recent(events, 12)]
