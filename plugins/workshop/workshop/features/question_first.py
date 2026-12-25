"""What a row asks of you, at the top of its detail: question_first.md."""

from collections.abc import Iterator
from typing import NamedTuple

from ..boardview import Line, Span, Standing, plain, rule, wrapped
from ..stopcards import ANSWERS, REPORT_ABOVE, numbered, with_talk
from .asks import Found

WHOLE = ("lead", "red")  # the kinds whose question holds all there is
BELOW = "Steps, log and cost"


class Part(NamedTuple):
    question: str
    why: list[str]
    options: list[tuple[int, str]]
    recommended: bool  # the first option is the one to take
    advice: list[str]


def asked(standing: Standing, ref: tuple[str, str] | None) -> Found | None:
    """The decision of a row, or of the run behind one. A row that waits by itself has none."""
    rows = [row for row in standing.rows if row.asked]
    mine = next((row.asked for row in rows if row.ref == ref), None)
    return mine or next((row.asked for row in rows if row.asked.run and (row.asked.run.repo, row.asked.run.key) == ref), None)


def parts(one: Found) -> Iterator[Part]:
    """Each question with its own options, numbered and ordered as its card has them."""
    if not one.cards:
        ranked = sorted(one.options, key=lambda option: option[0] != one.picked)
        options = [(n, f"{text} (recommended)" if n == one.picked else text) for n, text, _, _ in ranked]
        advice = [f"Recommendation: {one.why}"] * bool(one.why) + [f"Holds up: {one.holds_up}"] * (one.kind == "lead")
        yield Part(one.ask, [f"Why now: {line}" for line in one.why_now], options, one.picked is not None, advice)
    for card in map(with_talk, one.cards):
        advice = [line for line in card.context if line.startswith(("Recommendation: ", ANSWERS))]
        why = [line.replace("above", "below") if line in REPORT_ABOVE else line for line in card.context if line not in advice]
        yield Part(card.question, why, list(zip(numbered(card), (label for label, _, _ in card.options))), card.recommended, advice)


def hung(lead: str, text: str, width: int, style: str = "") -> list[Line]:
    rows = wrapped(text, width - len(lead)) or [plain()]
    return [plain(f"{' ' * len(lead) if n else lead}{row.text}", style) for n, row in enumerate(rows)]


def key_line(keys: list[tuple[str, int]]) -> list[Line]:
    return [Line([span for label, key in keys for span in (Span(f" {label} ", "button", f"key:{key}"), Span(" "))])] if keys else []


def view(one: Found, about: str, keys: list[tuple[str, int]], rest: list[Line], width: int) -> list[Line]:
    lines: list[Line] = []
    for n, part in enumerate(parts(one)):
        number = f"{one.number}  "
        lines += [plain()] * bool(n) + hung(" " * len(number) if n else number, part.question, width, "bold")
        lines += wrapped(about, width, "dim") if n == 0 else []
        lines += [plain()] * bool(part.why) + [row for line in part.why for row in wrapped(line, width)]
        lines += [plain()] * bool(part.options)
        for place, (at, text) in enumerate(part.options):
            first = part.recommended and place == 0
            lines += hung(f"{'›' if first else ' '} {at}. ", text, width, "bold" if first else "")
        lines += [plain()] * bool(part.advice) + [row for line in part.advice for row in wrapped(line, width)]
    if keys:
        lines += [plain(), *key_line(keys)]
    return [*lines, plain(), rule(BELOW, width), *rest] if rest else lines
