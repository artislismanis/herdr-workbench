"""The card a person decides from: an ask, why now, up to three options and a recommendation. The prompts that can stop a run ask for it, and this holds its limits."""
from __future__ import annotations

import re
from typing import NamedTuple

from .review import BRIEF_LINE, section

LINE = re.compile(r"^(?:[-*\s]*|\S+ asks: )\**(Overview|Ask|Why now|Option \d+|Fixes|Built on|Recommendation):\*{0,2}\s*(.+)$")
WORDS = {"Ask": 15, "Why now": 15, "Option": 20, "Recommendation": 15}
MOST_WHY, MOST_OPTIONS = 3, 3
OPENS = ("Overview", "Ask", "What")
RECOMMENDED = " (recommended)"
STARTS, STARTS_IF = "starts the build", "starts the build if the other picks fit too"
SETTLES, SETTLES_IF = "settles the plan, doesn't queue the work item", "settles the plan if the other picks fit too, doesn't queue the work item"
BACK = "sends the plan back"
EFFECTS = (STARTS, STARTS_IF, SETTLES, SETTLES_IF, BACK)  # what a pick at a gate does, as its label says it: features/gate_pick.md


class Card(NamedTuple):
    ask: str
    why_now: tuple[str, ...]
    options: tuple[tuple[int, str], ...]  # the number a card gave each option, and its words
    recommendation: str
    fixes: tuple[int, ...] = ()  # the options that ask the builder for a change: docs/reference/board.md
    built_on: int | None = None  # the option the plan is built on: features/gate_pick.md

    def picked(self) -> int | None:
        """The number of the option the recommendation starts with, where it lists one."""
        found = re.match(r"(\d+)\b", self.recommendation)
        return int(found[1]) if found and int(found[1]) in dict(self.options) else None

    def reason(self) -> str:
        return re.sub(r"^\d+\W*", "", self.recommendation).strip()


def bare(label: str) -> str:
    """An option's own words, without the marks a card puts after them."""
    said = label.removesuffix(RECOMMENDED)
    return next((said.removesuffix(f" ({effect})") for effect in EFFECTS if said.endswith(f" ({effect})")), said)


def joined(change: str, picks: list[tuple[str, str, str]]) -> tuple[str, str]:
    """The one command and the words a set of cards sends, from the ask, command and words of each pick. It approves only where each pick does. `change` sends the rest."""
    notes = "\n".join(f"{asked} {words}" for asked, _, words in picks if words)
    if all(command == "approve" for _, command, _ in picks):
        return "approve", notes
    return change if notes else picks[-1][1], notes


def spell(command: str, ref: str, *words: str) -> list[str]:
    """What a row of a card sends: its command, the run, then the step where the command names one."""
    name, _, step = command.partition(" ")
    return [one for one in (name, ref, step, *words) if one]


def shaped(text: str) -> bool:
    """Whether the text holds a brief: a `## Decision` section with a line of one, or else a line that opens one."""
    if found := section(text, "decision"):
        return any(LINE.match(line.strip()) or BRIEF_LINE.match(line.strip()) for line in found)
    return any((one := LINE.match(line.strip()) or BRIEF_LINE.match(line.strip())) and one[1] in OPENS for line in text.splitlines())


def parse(text: str, words: bool = True) -> tuple[str, list[Card], list[str]]:
    """How the asks fit together, each card, and each limit a card breaks. A second `Ask:` starts the next card. Word limits are left off for a card workshop writes."""
    overview, parts = "", [{"why": [], "options": []}]
    for line in section(text, "decision") or text.splitlines():
        found = LINE.match(line.strip())
        if not found:
            continue
        label, said = found[1], found[2].strip()
        if label == "Overview":
            overview = said
        elif label == "Ask":
            if "ask" in parts[-1]:
                parts.append({"why": [], "options": []})
            parts[-1]["ask"] = said
        elif label == "Why now":
            parts[-1]["why"].append(said)
        elif label == "Recommendation":
            parts[-1]["rec"] = said
        elif label == "Fixes":
            parts[-1]["fixes"] = tuple(map(int, said.split(","))) if re.fullmatch(r"\d{1,3}(\s*,\s*\d{1,3})*", said, re.ASCII) else ()
        elif label == "Built on":
            parts[-1].setdefault("built", []).append(said)
        else:
            parts[-1]["options"].append((int(label.split()[1]), said))
    cards, problems = [], []
    for n, part in enumerate(parts, 1):
        card = Card(part.get("ask", ""), tuple(part["why"]), tuple(part["options"]), part.get("rec", ""), part.get("fixes", ()), _built_on(part.get("built", []), part["options"]))
        cards.append(card)
        mine = _limits(card, words)
        problems += [f"Card {n}: {one}" if len(parts) > 1 else one for one in mine]
    return overview, cards, problems


def _built_on(said: list[str], options: list[tuple[int, str]]) -> int | None:
    """The option a card's one `Built on:` line names. Any other line counts as none, so it never breaks the card."""
    number = int(said[0]) if len(said) == 1 and re.fullmatch(r"\d{1,3}", said[0], re.ASCII) else None
    return number if [n for n, _ in options].count(number) == 1 else None


def _limits(card: Card, words: bool) -> list[str]:
    found = []
    if not card.ask:
        found.append("`Ask:` is missing. Write one question.")
    if not card.why_now:
        found.append("`Why now:` is missing. Write one to three lines.")
    elif len(card.why_now) > MOST_WHY:
        found.append(f"`Why now:` has {len(card.why_now)} lines. Write three at most.")
    if not card.options:
        found.append("`Option 1:` is missing. List one to three options.")
    elif len(card.options) > MOST_OPTIONS:
        found.append(f"`Option` has {len(card.options)} lines. List three at most.")
    if not card.recommendation:
        found.append("`Recommendation:` is missing. Start it with the number of an option.")
    elif card.options and card.picked() is None:
        found.append("`Recommendation:` names no listed option. Start it with the number of one.")
    if words:
        for label, said in [("Ask", card.ask), *(("Why now", one) for one in card.why_now), *(("Option", one) for _, one in card.options), ("Recommendation", card.recommendation)]:
            if len(said.split()) > WORDS[label]:
                found.append(f"`{label}:` has {len(said.split())} words. Write {WORDS[label]} at most.")
    return found
