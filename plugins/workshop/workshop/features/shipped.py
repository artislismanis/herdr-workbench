"""The Shipped tab of the board: shipped.md."""

import re
from collections import Counter, defaultdict
from itertools import groupby
from statistics import median
from typing import Any, NamedTuple

from ..boardview import Line, Span, cell, columns, number_of, plain, rule, wrapped
from ..events import ended_as
from ..outcomes import Merged
from ..shadow import claims
from ..stats import _counted_for, _merges, _totals, _week
from ..usage import spent_at

GONE = "#shipped"  # leads the ref of a line with no run file
KINDS = {"ticket": "tickets", "analysis": "analyses", "sweep": "sweeps"}


class Row(NamedTuple):
    repo: str
    key: str
    pr: str
    at: float
    title: str
    usd: float
    unpriced: bool
    rounds: int
    kind: str
    place: str  # where a ticket is, or how a run with no PR ended
    reverted: str  # the week workshop saw the revert, or empty

    @property
    def name(self) -> str:
        return f"{self.repo}/{self.key}"

    @property
    def number(self) -> str:
        return f"#{number_of(self.pr)}" if self.pr else ""


def delivered(events: list[dict[str, Any]]) -> list[Merged]:
    """Each merge, finished analysis run and finished sweep, newest first, with the spend that counts for it: shipped.md."""
    reports: list[Merged] = []
    began: dict[tuple[str, str], list[tuple[float, Merged | None]]] = {}
    for (repo, key), attempts in claims(events).items():
        report, starts = None, []
        for attempt in reversed(attempts):
            if end := next((e for e in attempt if ended_as(e) == "swept" or e["type"] == "finished" and ended_as(e) == "analysed"), None):
                report = Merged(repo, key, "", spent_at(end), end, attempt)
                reports.append(report)
            elif any(e["type"] == "merged" for e in attempt):
                report = None
            if report:
                report.spent.extend(e for e in attempt if e["type"] == "spent")
            starts.append((spent_at(attempt[0]), report))
        began[repo, key] = starts[::-1]
    for e in events:
        if e["type"] == "spent" and e["key"].startswith("prep-"):
            attempts_at = began.get((e["repo"], e["key"].removeprefix("prep-")), [])
            if report := next((one for at, one in attempts_at if at >= spent_at(e)), None):
                report.spent.append(e)
    taken = {id(e) for one in reports for e in one.spent}
    merges = _merges([e for e in events if id(e) not in taken])
    # The helpers `_merges` leaves out, added here so the figures of `workshop stats` stay as they are.
    by_pr, by_ticket = {}, defaultdict(list)
    for m in merges:
        by_pr[m.repo, number_of(m.pr)] = m
        by_ticket[m.repo, m.key].append(m)
        taken.update(id(e) for e in m.spent)
    for e in events:
        if e["type"] != "spent" or id(e) in taken:
            continue
        if on_pr := re.fullmatch(r"(?:rev|pr)-(\d+)", e["key"]):
            if found_pr := by_pr.get((e["repo"], on_pr[1])):
                found_pr.spent.append(e)
        elif e["key"].startswith("check-") and (found := by_ticket.get((e["repo"], e["key"].removeprefix("check-")))):
            _counted_for(found, e).spent.append(e)
    return sorted([*merges, *reports], key=lambda one: one.at, reverse=True)


def build(board: Any) -> list[Row]:
    reverted = {(e["repo"], e["pr"]): _week(spent_at(e)) for e in board.events if e["type"] == "reverted"}
    runs = {(run.repo, run.key): run for run in board.runs}
    rows = []
    for one in delivered(board.events):
        kind, place = {"swept": ("sweep", "swept"), "finished": ("analysis", "reported")}.get(one.event["type"]) or ("ticket", next((e["environment"] for e in reversed(one.attempt) if e["type"] == "deployed"), "merged"))
        run = runs.get((one.repo, one.key))
        spent = _totals(one.spent)
        rows.append(Row(one.repo, one.key, one.pr, one.at, board.title(run) if run else "", spent["usd"], spent["unpriced"], spent["rounds"], kind, place, reverted.get((one.repo, one.pr), "")))
    return rows


def rows_of(board: Any) -> list[Row]:
    """Kept on the board until the log grows or is read afresh, as the board redraws about once a second."""
    if not board.shipped or board.shipped[0] is not board.events or board.shipped[1] != len(board.events):
        board.shipped = (board.events, len(board.events), build(board))
    return board.shipped[2]


def money(usd: float, unpriced: bool) -> str:
    """A `+` says a round had no price, so the figure is not the whole cost."""
    return f"${usd:.2f}" + "+" * unpriced


def total(rows: list[Row]) -> str:
    return money(sum(row.usd for row in rows), any(row.unpriced for row in rows))


def fitted(wide: str, narrow: str, width: int) -> str:
    """`wide` where it fits the window, else `narrow`."""
    return wide if columns(f"  {wide}") <= width else narrow


def named(repo: str, rest: str, room: int, title: str = "") -> str:
    """`rest`, the ticket and PR, stays whole as it tells two lines apart. The title gets only the room the name leaves."""
    if columns(repo + rest) > room:
        kept = room - columns(rest)
        repo = cell(repo, kept).rstrip() if kept > 0 else ""
    name = repo + rest
    left = room - columns(name) - 1
    return f"{name} {cell(title, left).rstrip()}" if title and left > 1 else name


def listed(numbers: list[str], room: int) -> str:
    """As many whole PR numbers as fit, then `…` for the rest."""
    said = ", ".join(numbers)
    while numbers and columns(said) > room:
        numbers = numbers[:-1]
        said = ", ".join([*numbers, "…"])
    return said


def counted(rounds: int) -> str:
    return f"{rounds} round" + "s" * (rounds != 1)


def digest(rows: list[Row], now: float, width: int) -> list[Line]:
    """At most six lines on this week, or on the last week with anything."""
    this = _week(now)
    week = this if any(_week(row.at) == this for row in rows) else _week(rows[0].at)
    found = [row for row in rows if _week(row.at) == week]
    kinds = Counter(row.kind for row in found)
    said = [
        f"This week, from Monday {week} UTC" if week == this else f"Nothing yet this week. Week of {week}:",
        "Shipped: " + ", ".join(f"{kinds[one]} {one if kinds[one] == 1 else many}" for one, many in KINDS.items() if kinds[one]),
        f"Cost: {total(found)}, {counted(sum(row.rounds for row in found))}",
    ]
    dearest = max(found, key=lambda row: row.usd)
    if dearest.usd > 2 * median(row.usd for row in found):
        lead, cost = "Dearest, over twice the median:", money(dearest.usd, dearest.unpriced)
        if columns(f"  {lead} {cost} /{dearest.key}") > width:
            lead = "Dearest:"
        said.append(fitted(f"{lead} {dearest.name} {cost}", f"{lead} {cost} {named(dearest.repo, f'/{dearest.key}', width - columns(f'  {lead} {cost} '))}", width))
    longest = max(found, key=lambda row: row.rounds)
    if longest.rounds > min(row.rounds for row in found):
        said.append(fitted(f"Most rounds: {longest.name}, {longest.rounds}", f"Most rounds: {longest.rounds}, {named(longest.repo, f'/{longest.key}', width - columns(f'  Most rounds: {longest.rounds}, '))}", width))
    if back := [row for row in rows if row.reverted >= week]:
        said.append(fitted(f"Reverted: {', '.join(f'{row.name} {row.number}' for row in back)}", f"Reverted: {listed([row.number for row in back], width - columns('  Reverted: '))}", width))
    return [plain(cell(f"  {text}", width).rstrip(), "" if n else "bold") for n, text in enumerate(said)]


def gone_ref(row: Row) -> tuple[str, str]:
    return (GONE, f"{row.name}@{row.at}")


def line(row: Row, runs: set[tuple[str, str]], width: int) -> Line:
    tail = f" {money(row.usd, row.unpriced):>8} {row.rounds:>3}r {row.place:<8}"
    room = width - columns(tail)
    name = named(row.repo, f"/{row.key} {row.number}".rstrip(), room - 2, row.title)
    return Line([Span(cell(f"  {name}", room) + tail, "", (row.repo, row.key) if (row.repo, row.key) in runs else gone_ref(row))])


def view(board: Any, width: int) -> list[Line]:
    rows = rows_of(board)
    if not rows:
        return [plain("  Nothing shipped yet.", "dim")]
    wanted = board.filter.lower()
    shown = [row for row in rows if wanted in f"{row.name} {row.number} {row.title}".lower()]
    if not shown:
        return [plain(cell(f"  Nothing matches {board.filter}.", width).rstrip(), "dim")]
    runs = {(run.repo, run.key) for run in board.runs}
    lines = [] if wanted else digest(rows, board.clock(), width)
    for week, group in groupby(shown, lambda row: _week(row.at)):
        found = list(group)
        lines += [*([plain()] if lines else []), rule(f"Week of {week}  {len(found)} shipped  {total(found)}", width), *(line(row, runs, width) for row in found)]
    return lines


def link(board: Any, ref: tuple[str, str] | None) -> str:
    return next((row.pr for row in rows_of(board) if ref in ((row.repo, row.key), gone_ref(row))), "")


def gone(board: Any, ref: tuple[str, str], width: int) -> list[Line]:
    """The detail of a line with no run file."""
    repo, _, key = ref[1].rpartition("@")[0].rpartition("/")
    said = link(board, ref) or "It made no PR."
    head, slash, number = said.rpartition("/")
    parts = [said] if columns(said) <= width else [head + slash, number]  # a wrap could split the PR number: shipped.md
    return [rule(named(repo, f"/{key}", width - 5), width), *wrapped("Its run file is gone, so there is no detail to show.", width), plain(), *(one for part in parts for one in wrapped(part, width, "dim"))]
