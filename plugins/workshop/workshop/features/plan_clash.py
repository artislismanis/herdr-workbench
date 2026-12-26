"""Holds a run whose plan sets the opposite rule to another plan, until the Principal or the person settles it: plan_clash.md."""

import json
import re
import secrets
from collections import Counter
from pathlib import Path
from typing import Any

from .. import answers, hidden, lead, learn
from ..engine_base import HELD_CHECK, RETRY_AFTER, STOPS, delivers, files_of, planned, stack_of
from ..events import ID, NAME, Event, Field
from ..pipeline import contract_text, workflow_files
from ..review import section, verdicts
from ..said import PERSON, said_by
from ..shell import ToolError
from ..store import Run
from ..tools import UsageLimit
from . import note
from .plan_check import merged_at

PLANNER = "tasks"
LEVELS = ("low", "medium", "high")
WORDS = 15  # of a rule or a reason on the card, as the prompts ask for
PAIR = re.compile(r"###\s+#?(\S+)\s+and\s+#?(\S+)")
LINE = re.compile(r"[-*]\s+\**(?:Rule of #?(?P<rule>\S+?)|(?P<name>Risk|Recommendation|Settled)):\**\s*(?P<said>.*)")
# What a run logs with nobody deciding a rule. Any other kind of event asks the person: plan_clash.md, "What you have decided". `decided` repeats an act that has its own event.
SETTLE_NOTHING = frozenset(
    "board_ask budget check_failed checked claimed committed decided denied design_note discarded downgraded files_held files_outside_plan finding held hidden_checked hidden_touched later lead_left lead_retried move_failed "
    "new_model odd_cases offline overlap_found panel plan_checked plan_clash_found premise_checked premise_compared profiled proof rated refused report_failed resumed retried review_skipped rule_retried "
    "send_back_cause sent_to shadow size_flagged sized soft_limit spent stalled step stepped_up tested unanswered unparked worktree write_retried"
    .split()
)
WORDLESS = ("over-cap", "override", "pass", "restart", "resume", "retry")  # acts that settle nothing alone, as any words are in the log of answers
RATED = re.compile(r"(low|medium|high)\b\W*(.*)", re.IGNORECASE)


def one_line(text: Any) -> str:
    return " ".join(str(text or "").split())


def short(text: Any) -> str:
    words = one_line(text).rstrip(".").split()
    return " ".join(words[:WORDS]) + ("..." if len(words) > WORDS else "")


def filled(name: str, repo: str, fills: dict[str, str]) -> str:
    """In one pass, so a mark in the text of a work item stays as written."""
    return re.sub(r"\{([a-z]+)\}", lambda mark: fills.get(mark[1], mark[0]), contract_text(name, repo)).strip()


def merged(run: Run) -> bool:
    return bool(run.merged_by) or run.landed == "merged"


def plans(engine: Any, run: Run) -> dict[str, Run]:
    """By key, the deliveries in the repo to compare with: each with a plan that is still going, and each whose PR merged since this run began."""
    others = [r for r in engine.store.all() if r.repo == run.repo and delivers(r)]
    stack = stack_of(engine.store, run, others)
    since = {e["key"] for e in engine.store.history() if e["type"] == "merged" and e["repo"] == run.repo and merged_at(e) >= run.begun}
    return {r.key: r for r in others if r.key not in stack and (r.key in since if merged(r) else planned(r) and not r.landed)}


def written(engine: Any, repo: str) -> Counter[str]:
    """How many plans each work item has had, so one that was planned again counts as new."""
    return Counter(e["key"] for e in engine.store.history() if e["type"] == "step" and e["repo"] == repo and e["step"] == PLANNER and e["state"] == "done")


def design_of(engine: Any, run: Run) -> Path | None:
    """The design a talk wrote, beside the run or in the folder of its planning run."""
    found = [engine.store.files(run) / "design.md"]
    if engine.store.exists(run.repo, f"prep-{run.key}"):
        prep = engine.store.load(run.repo, f"prep-{run.key}")
        found += [engine._report(prep, step) for step in prep.pipeline["steps"] if step.get("section") == "Design"]
    return next((path for path in found if lead.read(path).strip()), None)


def listed(engine: Any, run: Run) -> str:
    lines = [f"- {run.key}, {'whose PR has merged' if merged(run) else 'an open run'}"]
    brief = engine.store.files(run) / "work-item.md"
    lines += [f"  - Work item: `{brief}`"] if lead.read(brief).strip() else []
    lines += [f"  - Design: `{design}`"] if (design := design_of(engine, run)) else []
    lines += [f"  - Files: {' '.join(f'`{path}`' for path in files)}"] if (files := run.files_planned or files_of(engine.store, run)) else []
    return "\n".join(lines)


def shown(engine: Any, run: Run, others: dict[str, Run]) -> str:
    """The prompt text on these plans, which then count as seen. Nothing where there are none."""
    if not others:
        return ""
    known = {key: one for key, one in run.plan_clash.get("settled", {}).items() if key in others}
    rules = [f"- {key}: {'the rule of ' + one['pick'] + ' holds: ' + held(run, one) if one['pick'] else 'settled, ' + one['why']}" for key, one in known.items()]
    settled = "\n\nThese clashes are settled. Follow each one, and keep its block as it was, with its `Settled` line:\n\n" + "\n".join(rules) if rules else ""
    signs = "\n".join(section(contract_text("weigh-clash.md", run.repo), "what counts as high"))
    text = filled("plan-clash.md", run.repo, {"key": run.key, "signs": signs, "plans": "\n".join(listed(engine, other) for other in others.values()) + settled})
    rounds = written(engine, run.repo)
    run.plan_clash["seen"] |= {key: rounds[key] for key in others}  # last, so an error above leaves them to be shown as the plan ends
    for one in known.values():
        one["owed"] = False
    return text


def held(run: Run, rule: dict[str, Any]) -> str:
    """The text of the rule that was picked."""
    return rule["ours" if rule["pick"] == run.key else "theirs"]


def prompt_added(engine: Any, run: Run, step: dict[str, Any]) -> str:
    if step["id"] != PLANNER or not delivers(run):
        return ""
    if run.plan_clash.get("asked") and [e["type"] for e in engine.store.events(run) if e.get("held_as", e["type"]) in ("wait", "answered")][-1:] == ["answered"]:
        by_person(engine, run, {})  # the planner had gone, so a new one reads the answer
    run.plan_clash = {"seen": {}, "settled": run.plan_clash.get("settled", {})}
    return shown(engine, run, plans(engine, run))


def read(text: str, key: str, known: set[str]) -> tuple[dict[str, dict[str, str]], list[str]]:
    """Each clash a task list names, by the other work item, and what is wrong with the section."""
    lines = section(text, "plan clash")
    found: dict[str, dict[str, str]] = {}
    wrong: list[str] = []
    block: dict[str, str] = {}
    for line in map(str.strip, lines):
        if line.startswith("#"):
            pair = PAIR.fullmatch(line)
            work_item = next((one for one in pair.groups() if one != key), "") if pair and key in pair.groups() else ""
            block = {"work_item": work_item}
            if work_item not in known:
                wrong.append(f"`{line}` names no work item you were shown. Write `### {key} and <the other work item>`.")
            elif work_item in found:
                wrong.append(f"{work_item} has two blocks. Put them in one.")
            else:
                found[work_item] = block
        elif said := LINE.fullmatch(line):
            field = said["name"].lower() if said["name"] else "ours" if said["rule"] == key else "theirs" if said["rule"] == block.get("work_item") else ""
            block[field] = said["said"].strip("` ")
    if not found and not wrong and lines and one_line(" ".join(lines)).lower() not in ("none", "none."):
        wrong.append(f"It has no block. Write one under `### {key} and <the other work item>`, or take the section out.")
    for work_item, one in found.items():
        missing = [name for name, there in ((f"Rule of {key}", one.get("ours")), (f"Rule of {work_item}", one.get("theirs")), ("Risk", RATED.fullmatch(one.get("risk", ""))), ("Recommendation", one.get("recommendation"))) if not there]
        wrong += [f"The block on {work_item} has no usable `{name}:` line." for name in missing]
    return found, wrong


def is_settled(run: Run, block: dict[str, str]) -> bool:
    """Whether this pair of rules was settled, whoever did it. Other rules on the same work item are a new clash."""
    rule = run.plan_clash.get("settled", {}).get(block["work_item"])
    return rule is not None and all(one_line(block.get(side)).casefold() == one_line(rule[side]).casefold() for side in ("ours", "theirs"))


def named(block: dict[str, str]) -> str:
    return block.get("settled", "").strip("`.").lstrip("#")


def unmarked(run: Run, found: dict[str, dict[str, str]], live: dict[str, Run]) -> dict[str, str]:
    """By work item, what is wrong with the record of each pick of the Principal: the plan has to say which rule holds."""
    wrong = {}
    for work_item, rule in run.plan_clash.get("settled", {}).items():
        block = found.get(work_item, {})
        if work_item in live and rule["by"] == "lead" and named(block) != rule["pick"] and (not block or is_settled(run, block)):
            wrong[work_item] = f"The clash with {work_item} is settled, and the rule of {rule['pick']} holds. Its block needs the line `- Settled: {rule['pick']}`."
    return wrong


def stops(engine: Any, run: Run, step: dict[str, Any]) -> bool:
    """As a plan ends: tells the planner of a plan it hasn't seen or a section it has to put right, or holds the run. False lets the step end."""
    state, report = run.plan_clash, engine._report(run, step)
    if step["id"] != PLANNER or not delivers(run) or "seen" not in state or not report.exists():
        return False
    text = report.read_text(encoding="utf-8", errors="replace")
    if verdicts(text)[-1:] != ["READY"]:
        return False
    live, rounds = plans(engine, run), written(engine, run.repo)
    new = {key: other for key, other in live.items() if state["seen"].get(key) != rounds[key]}
    found, wrong = read(text, run.key, set(state["seen"]) | set(new))
    if state.get("asked"):
        by_person(engine, run, found)
    if new:
        tell(engine, run, f"These plans were written after you were last shown any. Compare your plan with them too, then write `{report}` again.\n\n{shown(engine, run, new)}")
        return True
    if tell_picks(engine, run, live):
        return True
    left_out = unmarked(run, found, live)
    if wrong := [*wrong, *left_out.values()]:
        if state.get("told"):
            state["on_card"] = list(left_out)
            ask(engine, run, unread_card(run, report, left_out))
        else:
            state["told"] = True
            tell(engine, run, f"The `## Plan clash` section of `{report}` has to be put right. {' '.join(wrong)} Keep the rest as it is, and write the report again.")
        return True
    state["open"] = [clash_of(one) for work_item, one in found.items() if work_item in live and not is_settled(run, one)]
    if not state["open"]:
        return False
    for clash in state["open"]:
        engine.store.event(run, "plan_clash_found", clash=clash["id"], other=clash["work_item"], risk=clash["risk"])
    hold(engine, run)
    return True


def clash_of(block: dict[str, str]) -> dict[str, Any]:
    rated = RATED.fullmatch(block["risk"])
    assert rated is not None  # `read` made sure of it
    advice, _, why = block["recommendation"].partition(" ")
    return {"id": secrets.token_hex(4), "work_item":block["work_item"], "ours": block["ours"], "theirs": block["theirs"], "risk": rated[1].lower(), "why": rated[2], "advice": advice.strip("`,.:;").lstrip("#"), "advised": why}


def tell(engine: Any, run: Run, text: str) -> None:
    """A new turn for the planner. The clock starts again, as its last turn is logged and a wait is no work."""
    run.hold_back("")
    run.wake_at, run.deadline_from, run.started_at = 0.0, 0.0, engine.clock()
    engine._new_turn(run, run.step_agent or run.agent, text)


def hold(engine: Any, run: Run) -> None:
    run.hold_back(f"Waits for the Principal to weigh a clash with the plan of {' and '.join(one['work_item'] for one in run.plan_clash['open'])}.", "clash")
    run.wake_at, run.deadline_from, run.started_at = engine.clock() + HELD_CHECK, 0.0, engine.clock()


def waits(run: Run) -> bool:
    """Whether a clash of this run waits for the Principal."""
    step = run.current
    return bool(run.stands == "working" and run.phase == "prompted" and step and step["id"] == PLANNER and run.plan_clash.get("open") and not run.plan_clash.get("asked"))


def holds(engine: Any, run: Run, step: dict[str, Any]) -> bool:
    return waits(run) and carry_on(engine, run)


def released(run: Run) -> bool:
    """Whether a hold has just ended with nothing for the planner to do, asked once."""
    return bool(run.plan_clash.pop("released", False))


def carry_on(engine: Any, run: Run) -> bool:
    """Acts on each ruling that is saved. False once the step may end.

    Each act leaves a mark that is looked for first, so a tick killed halfway repeats nothing.
    """
    state, live = run.plan_clash, plans(engine, run)
    for clash in state["open"]:
        if clash["work_item"] not in live:
            clash["ruling"] = {"by": "ended", "pick": "", "risk": clash["risk"], "why": f"{clash['work_item']} has no plan going any more"}
    if any("ruling" not in clash for clash in state["open"]):
        hold(engine, run)
        return True
    for clash in list(state["open"]):
        rule = clash["ruling"]
        if rule["by"] == "lead" and (yours := decided(engine, live[clash["work_item"]] if rule["pick"] == run.key else run)):
            clash["ruling"] = rule = rule | {"by": "person", "risk": "high", "yours": yours}
        if rule["by"] == "lead" and rule["pick"] == run.key:
            try:
                pass_on(engine, run, live[clash["work_item"]], clash)
            except STOPS as failed:
                clash["ruling"] = rule = rule | {"by": "person", "yours": f"The run of {clash['work_item']} can take no note: {failed}"}
        if rule["by"] != "person":
            settle_one(engine, run, clash)
        engine.save(run)
    if state["open"]:
        state.pop("told", None)
        for clash in state["open"]:
            clash["merged"] = merged(live[clash["work_item"]])
        ask(engine, run, card(run, state["open"]))
        return True
    if tell_picks(engine, run, live):
        return True
    run.hold_back("")
    state["released"] = True
    return False


def tell_picks(engine: Any, run: Run, live: dict[str, Run]) -> bool:
    """Gives the planner each pick of the Principal it has yet to hear. One that can't be sent stays owed."""
    owed = {work_item: one for work_item, one in run.plan_clash.get("settled", {}).items() if one.get("owed") and work_item in live}
    if not owed:
        return False
    run.plan_clash.pop("told", None)
    said = "\n\n".join(f"The Principal weighed the clash with the plan of {work_item}. The rule of {one['pick']} holds: {held(run, one)} Why: {one['why']}\nAdd `- Settled: {one['pick']}` to its block, and keep both rules there as they are." for work_item, one in owed.items())
    tell(engine, run, f"{said}\n\nChange the plan to follow this wherever it says otherwise, then write `{engine.store.files(run) / 'tasks.md'}` again with its verdict line.")
    for one in owed.values():
        one["owed"] = False
    return True


def decides(event: dict[str, Any]) -> bool:
    """Whether the person may have decided something by this event. A kind nobody has listed counts."""
    if event["type"] == "intervened":
        return event["what"] not in WORDLESS
    if event["type"] == "note_left":
        return event.get("by") != note.LEAD
    if event["type"] == "plan_clash_settled":
        return event["by"] == "person"
    return event["type"] not in SETTLE_NOTHING


def decided(engine: Any, run: Run) -> str:
    """Why a pick against this work item is the person's, or nothing where the log shows no decision of theirs. Its planning run counts too."""
    against = f"The pick goes against {run.key}"
    if any(step["kind"] == "gate" and step.get("report") == PLANNER for step in run.pipeline["steps"][: run.step + 1]):
        return f"{against}, whose plan you approved or have been asked to"
    log = [e for e in engine.store.history() if e["repo"] == run.repo]
    ours = {run.key, f"prep-{run.key}"} | {e["key"] for e in log if e["type"] == "part_filed" and e["part"] == run.key}  # the talk that split it off planned it
    if given := [e.get("by") for e in answers.not_principals(engine.store) if e["repo"] == run.repo and e["key"] in ours and e["answer"] != e["act"]]:
        return f"{against}, where {'you gave an answer or a note' if PERSON in given else 'an answer or a note was given'}"
    for e in log:
        if e["key"] in ours and decides(e):
            return f"{against}, where the log has `{e['what'] if e['type'] == 'intervened' else e['type']}`, which can hold a decision of yours"
        if e["type"] == "plan_clash_settled" and e["by"] == "person" and (e["pick"] or e["other"]) == run.key:
            who = said_by(e.get("who"), "you")
            return f"{against}, and {who} settled its clash with {e['key']}" if who else f"{against}, and its clash with {e['key']} was settled"
    return ""


def pass_on(engine: Any, run: Run, other: Run, clash: dict[str, Any]) -> None:
    """Leaves the other run a note of the rule it has to follow, once."""
    if any(clash["id"] in one["text"] for one in other.guidance):
        return
    if other.pr:
        raise ToolError("its PR is open")
    rule = clash["ruling"]
    text = f"The Principal weighed a clash between this plan and the plan of {run.key}. The rule of {run.key} holds: {clash['ours']} It replaces this rule: {clash['theirs']} Why: {rule['why']} (clash {clash['id']})"
    line = ["--done-line", rule["line"], rule["new_line"]] if rule["line"] not in ("", "0") else ["--no-done-line"]
    note.note(engine, ["note", f"{other.repo}/{other.key}", text, *line], note.LEAD)


def settle_one(engine: Any, run: Run, clash: dict[str, Any]) -> None:
    rule, state = clash["ruling"], run.plan_clash
    log(engine, run, clash["id"], clash["work_item"], rule)
    if rule["by"] != "ended":  # that work item can come back with a new plan
        state.setdefault("settled", {})[clash["work_item"]] = {"id": clash["id"], "ours": clash["ours"], "theirs": clash["theirs"], "by": rule["by"], "pick": rule["pick"], "risk": rule["risk"], "why": rule["why"], "owed": rule["by"] == "lead"}
    state["open"].remove(clash)
    if rule["by"] in ("none", "ended"):  # nothing for the planner to change, so workshop closes the block for the builder
        mark(engine.store.files(run) / "tasks.md", run.key, clash["work_item"], f"no clash. {rule['why']}")


def log(engine: Any, run: Run, clash: str, work_item: str, rule: dict[str, Any]) -> None:
    """Once for each who settles it, as the person can overrule a pick of the Principal."""
    if not any(e["type"] == "plan_clash_settled" and (e["clash"], e["by"]) == (clash, rule["by"]) for e in engine.store.events(run)):
        engine.store.event(run, "plan_clash_settled", clash=clash, other=work_item, by=rule["by"], pick=rule["pick"], risk=rule["risk"], why=rule["why"], who=run.plan_clash.get("by", "") if rule["by"] == "person" else "")


def mark(path: Path, key: str, work_item: str, said: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    at = next((n for n, line in enumerate(lines) if (pair := PAIR.fullmatch(line.strip())) and set(pair.groups()) == {key, work_item}), None)
    if at is None:
        return
    end = next((n for n in range(at + 1, len(lines)) if lines[n].strip() and not LINE.fullmatch(lines[n].strip())), len(lines))
    last = max(n for n in range(at, end) if lines[n].strip())
    lines.insert(last + 1, f"- Settled: {one_line(said)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def by_person(engine: Any, run: Run, found: dict[str, dict[str, str]]) -> None:
    """Takes the answer as given. The planner has it, and its `Settled` line says what it made of it."""
    state = run.plan_clash

    def ruled(work_item: str, risk: str) -> dict[str, Any]:
        said = named(found.get(work_item, {}))
        who = said_by(state.get("by"), "the person,")
        return {"by": "person", "pick": said if said in (run.key, work_item) else "", "risk": risk, "why": f"by {who} in `answers.md`" if who else "answered in `answers.md`"}

    for clash in list(state.get("open", [])):
        clash["ruling"] = ruled(clash["work_item"], clash["ruling"]["risk"])
        settle_one(engine, run, clash)
    for work_item in state.pop("on_card", []):
        rule = state["settled"][work_item]
        if named(found.get(work_item, {})) != rule["pick"]:
            rule |= ruled(work_item, rule["risk"])
            log(engine, run, rule["id"], work_item, rule)
    state["asked"] = False


def ask(engine: Any, run: Run, brief: str) -> None:
    run.plan_clash["asked"] = True
    run.plan_clash.pop("by", None)  # who answers is for this ask alone
    run.hold_back("")
    run.wake_at, run.started_at = 0.0, engine.clock()
    engine.ask_again(run, brief, "clash")
    engine._block(run)


def card(run: Run, clashes: list[dict[str, Any]]) -> str:
    said = ["Overview: Each card is one clash with another plan."] if len(clashes) > 1 else []
    for clash in clashes:
        rule, other = clash["ruling"], clash["work_item"]
        clear = rule.get("clear", False)
        pick = rule["pick"] or (clash["advice"] if clash["advice"] in (run.key, other) else other)
        advised = f"the advice of the Principal. {short(rule['why'])}" if clear or rule["pick"] else f"the advice of the planner. {short(clash['advised'])}"
        said += [
            f"Ask: Which rule holds, the one of {run.key} or of {other}?",
            "Why now: Their plans set opposite rules for one behaviour, and neither may build the wrong one.",
            f"Why now: The risk is {rule['risk']}. {short(clash['why'])}",
            f"Why now: {one_line(rule['yours'])}.",
            f"Option 1: {run.key} holds: {short(clash['ours'])}. {f'{other} has merged, so it needs a new work item' if clash.get('merged') else f'You then tell {other}, with `workshop note`'}.",
            f"Option 2: {other} holds: {short(clash['theirs'])}. The plan of {run.key} then changes.",
            *(["Option 3: Both stand, as the Principal sees no clash. Neither plan changes."] if clear else []),
            f"Recommendation: {3 if clear else 1 if pick == run.key else 2}, {advised}",
        ]
    return "\n".join(said)


def unread_card(run: Run, report: Path, left_out: dict[str, str]) -> str:
    """The card once the planner was told and the section is still wrong. A pick of the Principal it leaves out is the person's to keep or overrule."""
    if left_out:
        said = ["Overview: Each card is one pick of the Principal that the plan leaves out."] if len(left_out) > 1 else []
        for work_item in left_out:
            rule = run.plan_clash["settled"][work_item]
            other = work_item if rule["pick"] == run.key else run.key
            said += [
                f"Ask: Does the pick of the Principal hold in the clash of {run.key} with {work_item}?",
                f"Why now: The Principal picked {rule['pick']}: {short(held(run, rule))}.",
                "Why now: The planner was told once, and its plan still leaves that out.",
                f"Option 1: The rule of {rule['pick']} holds. The planner adds it, for one more turn.",
                f"Option 2: The rule of {other} holds, or no clash is left.{f' You then tell {work_item}, with `workshop note`.' if other == work_item else ''}",
                f"Recommendation: 1, the advice of the Principal. {short(rule['why'])}",
            ]
        return "\n".join(said)
    return "\n".join([
        f"Ask: How does the plan of {run.key} settle its clash with another plan?",
        "Why now: The planner names a clash in a form workshop can't read, and was told once.",
        f"Why now: It is under `## Plan clash` in `{report}`.",
        "Option 1: Compare the plans again and write the section afresh. It costs one more turn.",
        "Option 2: Take the section out and build this plan as it stands. The clash may be real.",
        "Recommendation: 1, as a build on the wrong rule costs more than a turn.",
    ])


def unsafe(engine: Any, run: Run) -> str:
    """Why a clash with this work item in it is the person's, or nothing. A work item with no rating isn't taken as low."""
    try:
        why, risks = engine.high_risk(run)
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"plan clash: {failed}")
        return f"The risk of {run.key} can't be read"
    return f"{run.key}: {why}" if why else "" if any(risks) or run.cell.rpartition("-")[2] in LEVELS else f"{run.key} has no risk rating"


def ruling(engine: Any, run: Run, clash: dict[str, Any], found: dict[str, Any]) -> dict[str, Any]:
    """What comes of the look of the Principal at one clash. Only a rating below high on every side keeps it from the person."""
    entry = found.get("said", {}).get(clash["work_item"], {})
    clear, rating, why = entry.get("clash") is False, str(entry.get("risk") or "").lower(), one_line(entry.get("why"))
    pick = one_line(entry.get("pick")).lstrip("#")
    pick = pick if pick in (run.key, clash["work_item"]) else ""
    rated = [level for level in (clash["risk"], rating) if level in LEVELS]
    made = {"pick": "" if clear else pick, "risk": max(rated, key=LEVELS.index), "why": why, "clear": clear}
    other = plans(engine, run).get(clash["work_item"])
    for_you = found.get("failed") or ("" if entry else "The Principal gave no answer on it")
    if not for_you:
        for_you = next(filter(None, (unsafe(engine, one) for one in (run, other) if one)), "")
    if not for_you and not clear and rating not in LEVELS:
        for_you = "The Principal can't tell the risk"
    if not for_you and made["risk"] == "high":
        for_you = f"The {'Principal' if rating == 'high' else 'planner'} rates it high, so the call is yours"
    if not for_you and not clear and not pick:
        for_you = "The Principal picked neither rule"
    if for_you:
        return made | {"by": "person", "yours": for_you}
    return made | {"by": "none" if clear else "lead", "line": one_line(entry.get("done_line")), "new_line": one_line(entry.get("new_line"))}


def work_item_text(engine: Any, run: Run) -> str:
    files = engine.store.files(run)
    done = "\n".join(f"{number}. {line}" for number, line in enumerate(hidden.done_lines(lead.read(files / "tasks.md")), 1))
    design = lead.read(path, lead.GUIDANCE) if (path := design_of(engine, run)) else ""
    return "\n\n".join([f"# Work item {run.key}", lead.read(files / "work-item.md", lead.GUIDANCE), *([f"# Design of {run.key}\n\n{design}"] if design else []), f"# Done lines of the plan of {run.key}\n\n{done or 'None.'}"])


def weigh(engine: Any, run: Run, settings: dict[str, Any]) -> dict[str, Any] | None:
    """The look of the Principal at the clashes of one run, or why it made none. It changes no run."""
    state = run.plan_clash
    if not waits(run) or all("ruling" in clash for clash in state["open"]) or state.get("after", 0) > engine.clock() or lead.set_aside(engine, run):
        return None
    found: dict[str, Any] = {"repo": run.repo, "key": run.key, "ids": [clash["id"] for clash in state["open"]]}
    if settings.get("enabled") is False:
        return found | {"failed": "The Operator is off, so nobody weighed it"}
    if lead.spent_today(engine) >= settings.get("daily_usd", lead.DAILY_USD):
        return found | {"failed": "The Operator has spent its budget for today"}
    live = plans(engine, run)
    work_items = [run, *(live[clash["work_item"]] for clash in state["open"] if clash["work_item"] in live)]
    clashes = [{"work_item":one["work_item"], "its PR": "none" if (other := live.get(one["work_item"])) is None or not other.pr else "merged" if merged(other) else "open", f"rule of {run.key}": one["ours"], f"rule of {one['work_item']}": one["theirs"], "risk": one["risk"], "why": one["why"], "advice": f"{one['advice']} {one['advised']}"} for one in state["open"]]
    fills = {"key": run.key, "clashes": json.dumps(clashes, indent=1, ensure_ascii=False), "decisions": learn.standing(workflow_files(Path(run.repo_path), run.repo)) or "None yet.", "items": "\n\n".join(work_item_text(engine, one) for one in work_items)}
    try:
        reply = engine.tools.claude(filled("weigh-clash.md", run.repo, fills), settings.get("model", lead.MODEL), ["Read"], tags={"repo": run.repo, "ticket": run.key, "role": "operator", "step": "operator"})
        engine.store.event(run, "spent", step="operator", **{k: v for k, v in reply.items() if k != "result"})
        return found | {"said": {one_line(one["work_item"]).lstrip("#"): one for one in lead.loads(reply["result"])["clashes"]}}
    except UsageLimit as limited:
        engine.store.event(run, "check_failed", reason=f"plan clash: {limited}")
        return found | {"after": limited.resets + RETRY_AFTER}
    except (*STOPS, TypeError) as failed:
        engine.store.event(run, "check_failed", reason=f"plan clash: {failed}")
        return found | {"failed": "The answer of the Operator can't be read"}


def consult(engine: Any, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    return [found for run in engine.store.all() if (found := weigh(engine, run, cfg.get("lead", {})))]


def settle(engine: Any, looks: list[dict[str, Any]]) -> None:
    """Saves each ruling before anything acts on it, so a kill in between loses none."""
    for found in looks:
        run = engine.store.load(found["repo"], found["key"])
        if not waits(run) or lead.set_aside(engine, run):
            continue
        if "after" in found:
            run.plan_clash["after"] = found["after"]
            engine.save(run)
            continue
        for clash in run.plan_clash["open"]:
            if clash["id"] in found["ids"] and "ruling" not in clash:
                clash["ruling"] = ruling(engine, run, clash, found)
        run.wake_at = 0.0
        engine.save(run)
        engine.advance(run)


EVENTS = {
    "plan_clash_found": Event(
        "2026-12-24",
        "A plan set the opposite rule to the plan of another work item, and its run waits before the build.",
        {"clash": Field("the id of the clash", mark=ID), "other": Field("the key of the other work item", mark=ID), "risk": Field("the rating of the planner: `low`, `medium` or `high`", mark=NAME)},
    ),
    "plan_clash_settled": Event(
        "2026-12-24",
        "A clash between two plans was settled.",
        {
            "clash": Field("the id of the clash", mark=ID),
            "other": Field("the key of the other work item", mark=ID),
            "by": Field("`lead`, `person`, `none` where the Principal found no clash, or `ended` where the other run had no plan going any more", mark=NAME),
            "pick": Field("the work item whose rule holds, empty where there is none or the person said it in their own words", mark=ID),
            "risk": Field("the higher rating of the planner and the Principal", mark=NAME),
            "why": Field("the reason, as text"),
        },
        {"who": Field("where `by` is `person`, who answered the card: `person` or `principal`, else empty", "2026-12-25", mark=NAME)},
    ),
}
