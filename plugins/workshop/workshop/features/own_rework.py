"""A reply run on a low-risk work item builds the rework its plan recommends, with no yes: own_rework.md."""

import re
from typing import Any

from ..card import parse
from ..engine import STOPS, Engine, Park
from ..engine_base import delivers, pr_key
from ..events import ID, Event, Field
from ..hidden import done_lines
from ..pipeline import RISKS
from ..review import section
from ..said import said_by
from ..store import Run
from .protected_edit import protected
from .second_check import SENDER, ratings, round_limit

NO_FORM = "the report doesn't say which files the plan changes and whether it changes a done line"
# As many as one read of a PR's conversation holds, in `tools.SAID`: a full list can leave a person's words out.
HOLDS = {"reviews": 30, "comments": 30, "reviewThreads": 100}
NOTES = 20


def starts(engine: Engine, run: Run) -> str:
    """Starts the build where every condition is known to hold, else says which one stops it."""
    run.own_rework = ""
    try:
        found = _deliveries(engine, run)
        # First, as the plan says it changes a done line wherever the prompt listed none.
        unlisted = "workshop has no one delivery run for this PR" if len(found) != 1 else "" if _done(engine, found[0]) else "workshop has no done lines of the work item"
        why = unlisted or _plan_stops(engine, run) or _work_item_stops(engine, found[0]) or _pr_stops(engine, run)
    except (Park, *STOPS) as failed:
        why = f"workshop couldn't check it: {' '.join(str(failed).split())}"
    if why:
        return why
    delivery = found[0]
    used = delivery.loops.get(SENDER, 0)
    delivery.loops[SENDER] = used + 1
    engine.save(delivery)  # before the build, so a tick killed between them costs a round and never gives a free one
    run.own_rework = f"the work item is low risk, the PR is an open draft of workshop's, the plan changes no done line or protected file, no person has commented and it's round {used + 1} of {round_limit(delivery)}"
    engine.store.event(run, "own_rework", why=run.own_rework, delivery=delivery.key)
    run.step += 1
    return ""


def _deliveries(engine: Engine, run: Run) -> list[Run]:
    return [other for other in engine.store.all() if other.repo == run.repo and pr_key(other.pr) == pr_key(run.pr) and delivers(other) and not (other.landed or other.merged_by)]


def _done(engine: Engine, delivery: Run) -> list[str]:
    tasks = engine.store.files(delivery) / "tasks.md"
    return done_lines(tasks.read_text(encoding="utf-8")) if tasks.is_file() else []


def _plan_stops(engine: Engine, run: Run) -> str:
    report = engine._report(run, run.pipeline["steps"][run.index_of(run.current["report"])]).read_text(encoding="utf-8")
    _, cards, problems = parse(report)
    if problems or len(cards) != 1:
        return "its card can't be read as one card"
    if cards[0].built_on not in (None, *cards[0].fixes):
        return "its `Fixes:` line leaves out the option the plan is built on"
    if cards[0].picked() not in cards[0].fixes:
        return "its card recommends no option that builds the plan as written"
    if cards[0].built_on not in (None, cards[0].picked()):
        return "its card recommends another option than the one the plan is built on"
    files, done = (re.findall(rf"^{label}:(.*)$", report, re.MULTILINE) for label in ("Changes files", "Changes a done line"))
    if not section(report, "rework plan") or len(files) != 1 or len(done) != 1:
        return NO_FORM
    if (said := done[0].strip(" `.").lower()) != "no":
        return "the plan changes a done line" if said == "yes" else NO_FORM
    for path in (one.strip(" `").removeprefix("./") for one in files[0].split(",")):
        if not re.fullmatch(r"[^\s*?{}]+", path) or {"", ".", ".."} & set(path.split("/")):
            return NO_FORM
        if protected(path) or ".claude" in path.split("/"):
            return f"the plan changes a protected file, {path}"
    since = engine.store.events(run)
    since = since[max((at for at, event in enumerate(since) if event["type"] == "claimed"), default=0) :]
    if back := next((event for event in since if event["type"] == "rejected" or event["type"] == "sent_to" and event["step"] == run.current["report"] and event["by"] != "check"), None):
        who = said_by(back.get("who" if back["type"] == "sent_to" else "by"), "you")
        return f"{who} sent a plan of this run back" if who else "a plan of this run was sent back"
    return ""


def _work_item_stops(engine: Engine, delivery: Run) -> str:
    if delivery.hold_reason:
        return "the delivery run is on hold"
    known =[risk for risk in (*ratings(engine, delivery), engine.risk_for(delivery)) if risk in RISKS]
    if not known:
        return "the work item has no known risk"
    if (worst := max(known, key=RISKS.index)) != "low":
        return f"the work item is {worst} risk"
    if delivery.loops.get(SENDER, 0) >= (most := round_limit(delivery)):
        return f"the limit of {most} rounds with no person is used up"
    return ""


def _pr_stops(engine: Engine, run: Run) -> str:
    pr = engine.tools.pr_state(run.pr, fresh=True)
    if pr.get("state") != "OPEN" or pr.get("isDraft") is not True:
        return "the PR isn't an open draft"
    found = engine.tools.conversation(run.pr, fresh=True)
    threads = found["reviewThreads"]["nodes"]
    if any(len(found[kind]["nodes"]) >= most for kind, most in HOLDS.items()) or any(len(thread["comments"]["nodes"]) >= NOTES for thread in threads):
        return "the PR has more comments than one read holds"
    trusted, _ = engine.source_for(run).said(run.key, found)
    for node in (*trusted["reviews"], *trusted["comments"], *(note for thread in trusted["threads"] for note in thread["notes"])):
        author = node["author"] or {}
        own = author.get("login") == found["viewer"] and engine._split_quote(node["body"])[1].startswith(engine.mark)
        if author.get("__typename") != "Bot" and node["body"].strip() and not own:
            return f"{author.get('login', 'someone')} commented on the PR"
    return ""


def prompt_added(engine: Engine, run: Run, step: dict[str, Any]) -> str:
    """The done lines of the work item, so the plan can say whether it changes one."""
    if not (run.replying and step["id"] == "reply"):
        return ""
    found = _deliveries(engine, run)
    lines = _done(engine, found[0]) if len(found) == 1 else []
    return "\n".join(["The done lines of this pull request's work item are:", "", *(f"- {line}" for line in lines)]) if lines else ""


EVENTS = {
    "own_rework": Event(
        "2026-12-25",
        "A reply run started to build its rework with no yes from you: features/own_rework.md.",
        {"why": Field("what held, as text"), "delivery": Field("the key of the delivery run whose round it used", mark=ID)},
    )
}
