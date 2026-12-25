"""The card for a stopped run, which the board and the list of decisions both show: docs/reference/board.md."""

import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from . import stops
from .boardview import EDIT_HALF, edit_counts, files_name
from .card import BACK, RECOMMENDED, Card, parse, shaped
from .engine import Engine
from .engine_base import COMMITTED_SECRET, DATA_WAIT, MERGES, at_gate, at_rework_gate, fix_step, listed_prs, merge_heads
from .lead import question, repeated, seen_of, suggestion
from .reason_codes import leaked, moved, pushed_over
from .review import decisions
from .store import Run

TALK = "talk"
TALK_ROW = "Talk it through with Claude first"
SEND_BACK = "send-back"  # a stop's card opens the card of steps, as drop it opens its own
APPLY_EDIT = "apply-edit"
DROP_IT = "drop-it"
PROPOSAL_LINES = ("From:", "Into:")  # what workshop adds to a proposal's brief, which its card shows too
ANSWERS = "Your answer goes to: "  # the board never cuts this line: docs/reference/board.md
BRIEF = ("What", "Why", "Background", "Bottom line")
# What you get and give up by each row workshop writes, by the label `Engine.choices` gives it.
WEIGHED = {
    "Run it again": "may clear a passing fault, costs another run",
    "Run the step again": "a fresh try, pays for the step twice",
    "Send it back to an earlier step": "can fix the cause, repeats later steps",
    "Rethink the approach": "tries another way, pays for a rebuild",
    "Pass it as it is": "moves on now, leaves the findings in",
    "Go with its recommendation": "settles the finding, costs another run",
    "Go on from the PR's head": "keeps the new commits, they get read again",
    "Push it": "the fix reaches the PR, with no more edits",
    "Skip it": "moves on, without this one",
    "Create it": "files the work item, adds to the pile",
    "Close it": "tidies the list, drops that work item",
    "Post the comment": "tells them, under your name",
    "Write it": "agents follow the line from now",
    "Remove it": "drops a stale line, agents lose it",
    "Fine": "moves on, nothing changes",
    DATA_WAIT: "leaves your list, the run stays open",
    "Drop it": "frees the slot, ends the work",
}
CARRY_ON = "keeps the work, spends more"
MERGE_ROW = "lands the work, hard to undo"
GO_ON = "the run moves on, later changes cost more"
ACCEPTS_HOOKS = "accepts the new hooks, which skip the deny list"
KEEPS_SECRET = "keeps the secret if it's still committed"
ACCEPTS_PUSH = "accepts the commits someone else pushed"
STOPS_AGAIN = "accepts nothing, and stops again until their commits are merged into the worktree"
USUAL = "Recommendation: the first row, as the usual one here. Nothing was checked."
NO_ADVICE = "Recommendation: none, as a guard made this stop. Going on {accepts}."
REPORT_ABOVE = ("The card didn't parse, so read the full report above.", "The full report is above.")


def weighed(options: list[tuple[str, str, str]], risk: str = "") -> list[tuple[str, str, str]]:
    """Each row with its gain and its cost. `risk` is what going on would accept, which outweighs the usual words."""
    found = []
    for label, command, words in options:
        name = label.removesuffix(" (recommended)")
        gain = risk if risk and command in ("retry", "override") else WEIGHED.get(name) or (CARRY_ON if name.startswith("Carry on") else MERGE_ROW if command == "merge-listed" else GO_ON if command == "approve" else "")
        found.append((f"{label}: {gain}" if gain else label, command, words))
    return found

def named(run: Run) -> str:
    """As a command finds one run, when two repos share its key."""
    return f"{run.repo}/{run.key}"

class Ask(NamedTuple):
    """A question with what you need to answer it, the options, and room to say something else. Everything stays together, at the bottom."""

    key: str
    question: str
    context: tuple[str, ...]
    options: tuple[tuple[str, str, str], ...]  # label, command and words
    typed: str  # what writing your own answer means
    command: str  # and what it runs
    within: str = ""  # the repo already chosen, which the command needs in front of your words
    flags: tuple[str, ...] = ()  # chosen on an earlier card, and passed with this one's answer
    counted: bool = False  # a card for a run's own question, which the log counts
    recommended: bool = False  # the first option is the one the card recommends
    asked: str = ""  # the agent's ask, which a series sends
    links: tuple[tuple[str, str], ...] = ()  # what lies behind a stop's card, as kind and target
    numbers: tuple[int, ...] = ()  # the agent's own numbers for its rows, which its report cites
    stop: tuple[str, ...] = ()  # the stop it was drawn from, which its run must still be at to send. Empty sends anyway
    wrote: tuple[str, ...] = ()  # your typed words on the cards before this one
    logs: tuple[Callable[[], None], ...] = ()  # what logs the answers of those cards, run once the set is sent

def numbered(asking: Ask) -> list[int]:
    """The number each row of a card shows and is picked by."""
    top = max(asking.numbers, default=0)
    return [*asking.numbers, *range(top + 1, top + 1 + len(asking.options) - len(asking.numbers))]


def with_talk(card: Ask) -> Ask:
    """The card as the board shows it, which can also open a talk, for when one answer isn't enough."""
    return card._replace(options=(*card.options, (TALK_ROW, TALK, "")))


def accepted(run: Run) -> str:
    """What going on accepts where a guard found something, or nothing."""
    return ACCEPTS_HOOKS if run.hooks_pending else KEEPS_SECRET if leaked(run) else ACCEPTS_PUSH if moved(run) else STOPS_AGAIN if pushed_over(run) else ""


def guarded(run: Run) -> bool:
    """Whether a guard made this stop, so no agent may word its card and nothing is recommended: features/question_first.md."""
    return run.stands == "stop" and bool(accepted(run))


def stop_report(engine: Engine, run: Run) -> tuple[str, str]:
    """What the stopped step wrote, so the reason for stopping needs no second look."""
    if (run.stands not in ("stop", "wait") and run.landed != "dropped") or run.over_budget or run.current is None:  # a budget stop's reason is the spend, which the finished report would hide
        return "", ""
    if run.current.get("proposals"):
        return "proposals.json", engine.proposal(run)
    path = step_file(engine, run)
    return (path.name, path.read_text(encoding="utf-8", errors="replace")) if path else ("", "")


def step_file(engine: Engine, run: Run) -> Path | None:
    """The file the current step wrote, or at a gate the one it asks about."""
    step = run.current
    if step is None:
        return None
    if step.get("proposals"):
        path = engine.store.files(run) / "proposals.json"
    else:
        if step["kind"] == "gate":
            step = run.pipeline["steps"][run.index_of(step["report"])]
        path = engine.store.files(run) / files_name(step)
    return path if path.exists() else None


def listed_heads(engine: Engine, run: Run) -> tuple[str, ...]:
    folder = engine.store.files(run)
    heads = merge_heads(folder)
    return tuple(f"#{url.rsplit('/', 1)[-1]} {'at ' + heads[url][:7] if heads.get(url) else 'with no commit recorded, so it asks again'}" for url in listed_prs(folder))


def cards(engine: Engine, run: Run) -> list[Ask]:
    """One card per decision, each with how it fits in. No brief from the agent means the reason, and the report stays above, because a wall of it here helps nobody."""
    options, typed, command = engine.choices(run)
    if run.edit_digest:  # the diff and its yes are in a terminal: see features/protected_edit.md
        asked, *reasons = run.reason.splitlines()
        rows = (*[(f"Read the diff and answer in a terminal: `workshop {APPLY_EDIT} {named(run)}`", APPLY_EDIT, "")] * stops.fits(engine, run, APPLY_EDIT), ("Drop it", DROP_IT, ""))
        return [Ask(named(run), asked, (*edit_counts(run), *reasons, *[EDIT_HALF] * run.edit_write), rows, typed, command)]
    merge, own = [], options
    if (engine.store.files(run) / MERGES).exists():
        count = len(listed_prs(engine.store.files(run)))
        merge = [(f"Approve and merge the {count} PR{'s' * (count != 1)} listed", "merge-listed", "")]
        options = [*merge, *own]
    if guarded(run):
        return [stop_card(engine, run, [*listed_heads(engine, run)], own, merge, typed, command)]
    report = stop_report(engine, run)[1]
    source = run.reason if shaped(run.reason) else report
    if shaped(source) and not (run.current or {}).get("proposals"):
        return card_asks(engine, run, source, report, options, typed, command)
    if (run.current or {}).get("proposals"):
        options = weighed(options)
    overview, said = decisions(run.reason)
    if not said:
        overview, said = decisions(report)
    fits = [f"Overview: {overview}"] * bool(overview) + [*listed_heads(engine, run)]
    if not (run.current or {}).get("proposals") and not question(run):
        return [stop_card(engine, run, fits, own, merge, typed, command)]
    fits += again_lines(engine, run)
    if not said:
        return [Ask(named(run), run.reason.splitlines()[0], (*fits, *plain_lines(engine, report)), tuple(options), typed, command)]
    added = [line for line in report.splitlines() if line.startswith(PROPOSAL_LINES)] if (run.current or {}).get("proposals") else []
    return [Ask(named(run), said[0].get("Ask", run.reason.splitlines()[0]), (*fits, *(f"{label}: {said[0][label]}" for label in BRIEF if label in said[0]), *added), tuple(options), typed, command)]


def stop_card(engine: Engine, run: Run, fits: list[str], options: list[tuple[str, str, str]], merge: list[tuple[str, str, str]], typed: str, command: str) -> Ask:
    """A stop workshop makes itself, as a card. The recommendation is the first option `Engine.choices` gives, and drop it comes last, left off where there are no options so Enter never lands on it. A stop a guard made recommends nothing. A stop whose only option is to run it again also offers a send back, but not while hooks wait or on a committed secret, as a send back would accept either."""
    step = (run.current or {}).get("id", "")
    reasons = [line for line in run.reason.splitlines() if line.strip()] or [f"{run.key} stopped at {step}."]
    why = [f"Why now: {line}" for line in reasons[1:3]] or [f"Why now: It waits for you at {step}."]
    guard = guarded(run)
    if reading := (repeated if guard else suggestion)(engine, run):
        why = [*why[:2], f"Why now: {reading}" if reading == repeated(engine, run) else f"Why now: The Operator: {reading}"]
    if options == [("Run it again", "retry", "")]:
        options = [*options, *([("Send it back to an earlier step", SEND_BACK, "")] if stops.fits(engine, run, "send-to") and engine.targets(run) and not run.hooks_pending and COMMITTED_SECRET not in run.reason else [])]
    mine = [(f"{label} (recommended)" if n == 0 and not guard else label, cmd, words) for n, (label, cmd, words) in enumerate(options)]
    rows = [*mine[:1], *merge, *mine[1:]]
    rows += [("Drop it", DROP_IT, "")] * bool(rows)
    advice = NO_ADVICE.format(accepts=accepted(run)) if guard else USUAL
    return Ask(named(run), reasons[0], (*fits, *why, *[advice] * bool(options)), tuple(weighed(rows, accepted(run))), typed, command, recommended=bool(options) and not guard)


def again_lines(engine: Engine, run: Run) -> list[str]:
    """The line on the retry, for a card built from a report."""
    return [f"Why now: {again}"] if (again := repeated(engine, run)) else []


def lead_cards(engine: Engine, run: Run, found: list[Card]) -> list[Card]:
    """The Operator's sharper card for the question, or none where it breaks a limit, or gives other cards, option numbers or recommendation than the agent did."""
    seen = seen_of(engine.store.files(run))
    if seen.get("question") != run.reason or seen.get("answer") or not seen.get("card"):
        return []
    _, mine, problems = parse(seen["card"])
    same = len(mine) == len(found) and all(sorted(n for n, _ in a.options) == sorted(n for n, _ in b.options) and a.picked() == b.picked() for a, b in zip(mine, found))
    return [] if problems or not same else mine


def card_asks(engine: Engine, run: Run, source: str, report: str, options: list[tuple[str, str, str]], typed: str, command: str) -> list[Ask]:
    """One card per decision. The agent's options come first with its recommendation picked, then the stop's own. A card that doesn't parse says so and leaves the report to read."""
    agent = bool(re.match(r"\S+ asks: ", run.reason)) or source is not run.reason  # a question workshop puts itself has lists that run on
    overview, found, problems = parse(source, words=agent)
    options = options if agent else weighed(options)
    rework = at_gate(run) and at_rework_gate(run)
    fits = [f"Overview: {overview}"] * bool(overview) + [*listed_heads(engine, run), *again_lines(engine, run)]
    fits += run.reason.splitlines()[1:] if rework else []  # why workshop didn't start the build itself
    if problems:
        title = next((item["Ask"] for item in decisions(source)[1] if "Ask" in item), run.reason.splitlines()[0])
        return [Ask(named(run), title, (*fits, REPORT_ABOVE[0] if report else "The card didn't parse."), tuple(options), typed, command)]
    from .features import gate_pick  # here, as `workshop update` loads no feature file

    fix = fix_step(run) if stops.fits(engine, run, "send-to") else ""
    starts = gate_pick.effect(run, found) if agent else ""
    asks, lead = [], lead_cards(engine, run, found) if agent and question(run) else []
    for n, card in enumerate(found, 1):
        first = card.picked()
        shown = lead[n - 1] if lead else card
        ordered = sorted(card.options, key=lambda one: one[0] != first)
        lines = [f"Why now: {line}" for line in shown.why_now]
        lines += [] if agent else [f"- {words}" for _, words in ordered]
        if reason := shown.reason():
            lines.append(f"Recommendation: {reason}" if agent else f"Recommendation: {dict(ordered)[first].rstrip('.')}, {reason}")
        yes = first if rework and len(found) == 1 and first in card.fixes else None  # sent as typed words, the pick would plan again
        mine = tuple((f"{words} (recommended)" if first and i == 0 else words, *(("approve", "") if number == yes else (f"send-to {fix}" if fix and number in card.fixes else command, words))) for i, (number, words) in enumerate(ordered)) if agent else ()
        if starts:
            mine = tuple((f"{words} ({starts if number == card.built_on else BACK})" + RECOMMENDED * bool(first and i == 0), "approve" if number == card.built_on else command, words) for i, (number, words) in enumerate(ordered))
        numbers = tuple(number for number, _ in ordered) if agent else ()
        lines += [f"{ANSWERS}{card.ask}"] * (shown.ask != card.ask)
        title = shown.ask if len(found) == 1 else f"{n} of {len(found)}: {shown.ask}"
        if len(found) == 1:
            asks.append(Ask(named(run), title, (*fits, *lines), (*mine, *options), typed, command, recommended=bool(mine and first), numbers=numbers))
        else:
            agree = (("Agree", mine[0][1] if mine and first and fix else options[0][1], options[0][2]),) if options else ()
            if starts:
                agree = (("Agree", "approve", dict(card.options)[card.built_on]),)
                lines.append(f"Agree picks option {card.built_on}, which the plan is built on.")
            asks.append(Ask(named(run), title, (*fits, *lines), (*mine, *agree), "Say what to do instead", command, recommended=bool(mine and first), asked=card.ask, numbers=numbers))
    return asks


def plain_lines(engine: Engine, report: str) -> tuple[str, ...]:
    """A proposal's own lines are a brief already, and anything else stays in the panel above."""
    lines = tuple(line for line in report.splitlines() if line.startswith(("Why:", "Background:", "Bottom line:", "Overview:", *PROPOSAL_LINES)))
    return lines or ((REPORT_ABOVE[1],) if report else ())
