"""Workshop checks each finding a reviewer calls `pre-existing`, by its `Breaks:` line, its test or `git blame`: pre_existing.md."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import findings as ledger, followups, hidden
from ..engine import Engine
from ..engine_base import STOPS, Park, _review_files, _sorts_findings
from ..engine_finding_tests import record_key, side_of
from ..engine_steps import SECURITY_NOTE
from ..events import ID, Event, Field
from ..pipeline import is_security
from ..proof import cannot_run, finding_tests
from ..review import as_kind, fenced, finding_blocks, findings, review_report, with_own_lines
from ..store import Run

SPAN = r"\d+(?:[-–]\d+)?(?![\w%]|[.–-]\d)"
JOIN = r"(?: *[,;] *(?:and +)?| +and +)"
LIST = rf"{SPAN}(?:{JOIN}{SPAN})*"
ENDED = r"(?=[.;)]|\s*\Z| +and +`?[^\s`]*:\d)"
READ = re.compile(rf"`[^`\n]+:{LIST}`|(?:{ledger.NAMED.pattern.removesuffix(r'\d+')}|(?<![^\s`(]):)(?:{LIST}{ENDED}|{SPAN})|\b[Ll]ines? {SPAN}(?! (?:of|in)\b)")
NUMBER = re.compile(r"(?<![^\s`(])\d+(?:\.\d+)+\b|(\b_*L?\d+(?:st|nd|rd|th)?_*\b)")  # a decimal is no line, so only the group counts
RANGE = re.compile(r"((?<![^\s`(])([^\s`(]*):\d+)`?(?: to |[-–])`?\2?:(?=\d)|(\b[Ll]ines \d+) to (?=\d)")
FILE = re.compile(r"(?<![\w.@+/-])[\w.@+/-]*\w\.[a-z]\w*")
BETWEEN = re.compile(rf"(?<=[\d`]){JOIN}")
PLACE = re.compile(r"(.+?):(\d+)(?:[-–](\d+))?")
OLD, TOUCHED, UNCHECKED = "old", "touched", "unchecked"
BY = BY_TEST, BY_LINE, BY_PUBLIC = "by_test", "by_line", "by_public"
# The words of a prompt that say it asks for the line. A prompt sent before it did must turn nothing on a missing one.
ASKED = "Workshop reads the `Breaks:` line, and turns a `pre-existing` finding that lacks it into `blocking`."
LABEL = r"\s*(?:[-*+]\s+|\d+[.)]\s+)?[*_`]*(?:{})[*_`]*\s*:"
BREAKS = re.compile(LABEL.format("Breaks") + r"(.*)", re.IGNORECASE)
LABELLED = re.compile(LABEL.format("Breaks|Test|Files"), re.IGNORECASE)
UNTITLED = "its title is left out, as this repo is public and the work item isn't an issue here"
CLOSES = re.compile(r"\b(?:(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+)+(?=\S*(?:#|/issues/|GH-)\d)", re.IGNORECASE)


def places(finding: dict[str, str], block: str) -> list[str]:
    """What the heading gives as its place, or else each line in the text, with its file. Any number left over comes last, as text no look can read: pre_existing.md."""
    text = RANGE.sub(lambda at: f"{at[1] or at[3]}-", finding["location"] or block)
    if finding["location"]:
        return _with_files(text, "")[0]
    named, path, end = [], "", 0
    for match in READ.finditer(text):
        since = FILE.findall(re.split(r"\.\s|\n", text[end : match.start()])[-1])
        found, path = _with_files(re.sub(r"^[Ll]ines? ", "", match[0]), since[-1] if since else path)
        named, end = named + found, match.end()
    left = ", ".join(filter(None, NUMBER.findall(READ.sub("|", text))))
    return [*named, left] if named and left else named


def _with_files(text: str, path: str) -> tuple[list[str], str]:
    """Each place in a list, where a line alone takes the file before it, and the last file."""
    named = []
    for part in (part.strip(" `") for part in BETWEEN.split(text)):
        if at := PLACE.fullmatch(part):
            path = at[1]
        named.append(f"{path}:{part.removeprefix(':')}" if path and re.fullmatch(f":?{SPAN}", part) else part)
    return named, path


def asked(engine: Engine, run: Run, step: dict[str, Any]) -> bool:
    """Whether the prompt this round was sent asks for the `Breaks:` line."""
    if "id" not in step:
        return False
    sent = engine.store.files(run) / f"prompt-{step['id']}-{engine._round(run, step)}.md"
    return sent.exists() and ASKED in sent.read_text(encoding="utf-8")


def checked(engine: Engine, run: Run, step: dict[str, Any], text: str, saved: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """The report with each `pre-existing` finding that doesn't stand as `blocking`, and the answers not yet in `saved`. One turned stays so for the round, whatever the reviewer writes over it. One with a work item stays until its `Breaks:` line names something."""
    old = [] if run.reviewing else [f for f in findings(text) or [] if f["kind"] == "pre-existing"]
    if not old:
        return text, []
    blocks, new, why, notes = finding_blocks(text), [], {}, {}
    asks, public = asked(engine, run, step), _exposed(run, step, old)
    known = {(d["id"], d["summary"], d["lines"]): d for d in saved if "lines" in d}
    settled = {(d["id"], d["summary"]): d for d in known.values() if d["said"] or d["lines"] in BY}
    for finding in old:
        name = finding["id"], finding["summary"]
        answer = settled.get(name)
        if answer and not answer["said"] and asks and _breaks(blocks[finding["id"]]):
            answer = None  # a work item gives way to the line, whichever turn it came in
        answer = answer or dict(zip(("id", "summary"), name)) | _decided(engine, run, step, finding, blocks[finding["id"]], saved, asks, public)
        if answer["said"]:
            why[finding["id"]] = answer["said"]
        elif answer.get("note"):
            notes[finding["id"]] = answer["note"]
        if (*name, answer["lines"]) not in known:
            new.append(answer)
    text = as_kind(text, notes, "pre-existing", "pre-existing") if notes else text
    return as_kind(text, why, "pre-existing", "blocking") if why else text, new


def _exposed(run: Run, step: dict[str, Any], old: list[dict[str, str]]) -> bool:
    """Whether a security fault here can be read by anyone. A repo that won't say counts as public."""
    if not any(_is_fault(step, finding) for finding in old):
        return False
    try:
        return followups.public(run)
    except (*STOPS, TypeError, AttributeError):
        return True


def _is_fault(step: dict[str, Any], finding: dict[str, str]) -> bool:
    return is_security(step) or bool(SECURITY_NOTE.match(finding["summary"]))


def _breaks(block: str) -> str:
    """Why the `Breaks:` line of a finding has it block. Nothing where it says `none`."""
    lines = block.splitlines()
    code = fenced(lines)
    said = [match[1] for number, line in enumerate(lines) if number not in code and (match := BREAKS.match(line))]
    if len(said) != 1:
        return "it has more than one `Breaks:` line" if said else "it has no `Breaks:` line"
    words = said[0].strip("*_`. \t")
    return "" if words.lower() == "none" else f"its `Breaks:` line says {words}" if words else "its `Breaks:` line is empty"


def _decided(engine: Engine, run: Run, step: dict[str, Any], finding: dict[str, str], block: str, saved: list[dict[str, Any]], asks: bool, public: bool) -> dict[str, Any]:
    """What decided on a finding, and what it is told under its heading: `said` where it blocks, or `note` where it keeps its label. The order is in pre_existing.md."""
    def answer(lines: str, why: str = "", note: str = "", failed: str = "") -> dict[str, Any]:
        return {"lines": lines, "said": f"Workshop turned this from `pre-existing` into `blocking`, as {why}." if why else "", "note": note, "failed": failed}

    if public and _is_fault(step, finding):
        return answer(BY_PUBLIC, "it is a security fault, and the repo is public or workshop can't tell")
    note = ""
    if asks:
        if why := _breaks(block):
            return answer(BY_LINE, why)
        ours = {d.get("note") for d in saved} - {None, ""}  # whole, as a reviewer can start a line with the same words
        block = "\n".join(line for line in block.splitlines() if line not in ours and not LABELLED.match(line))
        if work_item := _work_item(engine, run, step, finding, block):
            return answer(BY_TEST, note=f"Workshop has {work_item['link']} for this, so it keeps its label.")
        shown, note = _shown(engine, run, step, finding, block, saved)
        if shown == "new":
            return answer(BY_TEST, note)
        if shown == "old":
            place, test = finding["location"] or ", ".join(places(finding, block)), _run_of(saved, finding)
            try:
                work_item = followups.file_old(engine, run, step, finding, place, "\n".join(block.splitlines()[1:]).strip(), test["test"], test["files"])
            except (*STOPS, TypeError, AttributeError) as failed:
                return answer(BY_TEST, f"its test fails where the branch began too, and workshop has no work item for it: {failed}", failed=f"no work item: {failed}")
            return answer(BY_TEST, note=f"Workshop has {work_item['link']} for this, as its test fails where the branch began too.")
    lines, touched, failed = _look(engine, run, places(finding, block))
    return answer(lines, f"the branch changed {', '.join(f'`{place}`' for place in touched)}" if touched else "", note, failed)


def _work_item(engine: Engine, run: Run, step: dict[str, Any], finding: dict[str, str], block: str) -> dict[str, Any] | None:
    """The work item an earlier look has for this finding. One in other words takes a judge, as a reviewer can use an id again."""
    key = ledger.key(step["id"], finding["id"])
    held = [d for d in followups.old_faults(engine, run) if d["finding"] == key]
    return next((d for d in reversed(held) if d["summary"] == finding["summary"] or engine._judge(run, step, "same-finding.md", old=d["summary"], new=block)[0] == "SAME"), None)


def _run_of(saved: list[dict[str, Any]], finding: dict[str, str]) -> dict[str, Any]:
    return next((d for d in reversed(saved) if "test" in d and (d["id"], d["summary"]) == (finding["id"], finding["summary"])), {})


def _shown(engine: Engine, run: Run, step: dict[str, Any], finding: dict[str, str], block: str, saved: list[dict[str, Any]]) -> tuple[str, str]:
    """What the runs of its test show, `old`, `new` or nothing, with the words for the report."""
    tested = _run_of(saved, finding)
    if not tested:
        return "", ""
    if tested["problem"]:
        return "", f"Workshop didn't run its test, as {tested['problem'].rstrip('.')}."
    base, head = tested["base"], tested.get("head", {})
    if base["cannot"]:
        return "", f"Workshop's run of its test where the branch began shows nothing, as {base['cannot']}."
    if not head:  # `begins` stops between the two runs where the review left changes
        return "", "Workshop didn't run its test on the branch, as the files or the commits of the branch changed."
    if head["result"] == "0":
        return "", "Workshop ran its test, which passes on the branch, so it shows no fault there."
    if base["result"] == "0":
        return "new", "its test passes where the branch began and fails on the branch"
    if "judged" not in tested:
        tested["judged"] = engine._judge(run, step, "same-reason.md", finding=block, test="\n\n".join(tested["files"].values()), base=base["report"], branch=head["report"])
    word, reason = tested["judged"]
    return ("old", "") if word == "SAME" else ("", f"Workshop ran its test, which fails on both sides, but not clearly for this reason: {reason}")


def begins(engine: Engine, run: Run, step: dict[str, Any]) -> bool:
    """Whether a finding's test was started, first where the branch began and then on the branch. The reviewer's turn has ended."""
    report = engine._report(run, step)
    if run.reviewing or not _sorts_findings(step) or not report.exists() or not engine._wants_tests(run) or not asked(engine, run, step):
        return False
    text = report.read_text(encoding="utf-8", errors="replace")
    named = finding_tests(text, "pre-existing")
    if not named or review_report(text)["verdict"] not in step["verdict"]:
        return False
    path = engine.store.files(run) / _review_files(step)[1]
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    answered = {(d["id"], d["summary"]) for d in saved if "reason" in d or "lines" in d}
    blocks = finding_blocks(text)
    due = [f for f in findings(text) or [] if f["id"] in named and (f["id"], f["summary"]) not in answered and not _breaks(blocks[f["id"]])]
    public = _exposed(run, step, due)
    due = [f for f in due if not (public and _is_fault(step, f)) and not _work_item(engine, run, step, f, blocks[f["id"]])]
    if not due or step.get("read_only") and engine._kept_edits(run, step) and (engine._owned(run) or not _only_new_files(engine, run)):
        return False
    started: list[bool] = []
    _guarded(engine, run, step, lambda: started.append(any(_started(engine, run, step, f, *named[f["id"]], saved, path) for f in due)))
    return started[0]


def _guarded(engine: Engine, run: Run, step: dict[str, Any], act: Callable[[], None]) -> None:
    """A stop in a test's run ends the review's turn too, so it says where the review left changes."""
    try:
        engine._guarded(run, act)
    except (Park, *STOPS) as stop:
        if run.proof_laid or not step.get("read_only") or not engine._kept_edits(run, step):  # with the base's files still there, nothing can be told apart
            raise
        raise Park(f"{step['id']} is read-only but changed files. {stop}", "rule") from stop


def _only_new_files(engine: Engine, run: Run) -> bool:
    """Whether new files are all that differs from what the review read. A run puts them back as it found them."""
    work, before = Path(run.worktree), set(run.baseline)
    now = set(engine.tools.changes(work))
    return engine.tools.head(work) == run.read_head and before <= now and all(line.startswith(("??", "A ")) for line in now - before)


def _started(engine: Engine, run: Run, step: dict[str, Any], finding: dict[str, str], test: str, paths: list[str], saved: list[dict[str, Any]], path: Path) -> bool:
    """Starts the next run a finding's test needs, if it needs one."""
    work, key = Path(run.worktree), record_key(step, finding["id"])
    engine._restore_proof(run)
    if not (tested := _run_of(saved, finding)):
        copies, problem = engine._copies(run, key, paths)
        tested = {"id": finding["id"], "summary": finding["summary"], "test": test, "files": copies, "problem": problem}
        saved.append(tested)
    side = "" if tested["problem"] else "base" if "base" not in tested else "head" if "head" not in tested and not tested["base"]["cannot"] else ""
    if side:
        run.proof_tree = engine.tools.proof_snapshot(work)
        fork = engine.tools.fork_point(work, run.base)
        there = [name for name in tested["files"] if side == "base" and any(engine.tools.file_at(work, tree, name) is not None for tree in (fork, run.proof_tree))]
        laid = engine.tools.with_files(work, fork if side == "base" else run.proof_tree, tested["files"])
        if there or (there := engine.tools.in_the_way(work, run.proof_tree, laid)):
            tested["problem"], side = f"{', '.join(there)} is there already, and a finding's test is a new file", ""
    path.write_text(json.dumps(saved), encoding="utf-8")
    if not side:
        return False
    run.proof_base, run.proof_laid, run.proof_test = laid, True, tested["test"]
    engine.save(run)  # before a file moves, so a tick killed here still puts them back
    engine.tools.lay_tree(work, run.proof_tree, laid)
    engine._run_test(run, _proof_step(run), f"old-{side}-{side_of(key)}", run.proof_test)
    return True


def _proof_step(run: Run) -> dict[str, Any]:
    """For its time limit, as the review's own is an agent's."""
    return next((s for s in run.pipeline["steps"] if s["kind"] == "proof"), {})


def ran(engine: Engine, run: Run, step: dict[str, Any]) -> bool:
    """Whether the test now running has ended. Its result is saved, and the step is back where its agent left it."""
    phase, since, ended = run.phase, run.started_at, []
    _guarded(engine, run, step, lambda: ended.append(engine._test_ended(run, _proof_step(run))))
    if not (result := ended[0]):
        return False
    path = engine.store.files(run) / _review_files(step)[1]
    saved = json.loads(path.read_text(encoding="utf-8"))
    side, _, name = phase.removeprefix("proof-old-").partition("-")
    log = hidden.command_file(engine.store.files(run), phase, "log")
    output = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    tested = next(d for d in reversed(saved) if "test" in d and not d["problem"] and side_of(record_key(step, d["id"])) == name)
    tested[side] = {"result": result, "cannot": "" if result == "0" else cannot_run(result, output), "report": engine._run_report(run, phase.removeprefix("proof-"), result, "Where the branch began" if side == "base" else "The branch")}
    path.write_text(json.dumps(saved), encoding="utf-8")
    now = engine.clock()
    run.deadline_from += now - since if run.deadline_from else 0  # the tests' time isn't the agent's
    run.phase, run.started_at, run.line_seen = "prompted", now, now
    engine.save(run)  # before a model or a tracker is asked, so a tick killed there goes on from here
    return True


def work_items(engine: Engine, run: Run, step: dict[str, Any]) -> dict[str, str]:
    """By id, what the handover says in place of `candidate follow-up` for a finding with a work item."""
    return {d["id"]: f"pre-existing, in {d['link']}" for d in followups.old_faults(engine, run) if d["step"] == step["id"]}


def lines(engine: Engine, run: Run) -> dict[str, str]:
    """A line of the PR text for each work item, by the start that marks it as workshop's. No word in it has GitHub close the work item."""
    return {start: f"{start} {CLOSES.sub('', d['title']) or UNTITLED}" for d in followups.old_faults(engine, run) if (start := f"- {d['link']}:")}


def with_lines(text: str, found: dict[str, str]) -> str:
    return with_own_lines(text, "Old faults", lambda line: line.strip().startswith(tuple(found)), list(found.values())) if found else text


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
    old, touched, unchecked, by_test, by_line, by_public = ([d["id"] for d in new if d["lines"] == lines] for lines in (OLD, TOUCHED, UNCHECKED, *BY))
    engine.store.event(run, "blamed", step=step["id"], old=old, touched=touched, unchecked=unchecked, by_test=by_test, by_line=by_line, by_public=by_public)
    for reason in dict.fromkeys(d["failed"] for d in new if d["failed"]):
        engine.store.event(run, "check_failed", reason=f"pre-existing finding: {reason}")


def turned(saved: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    """What workshop said of each finding it made `blocking` this round, by id and summary."""
    return {(d["id"], d["summary"]): d["said"] for d in saved if "lines" in d and d["said"]}


def handover(engine: Engine, run: Run, events: list[dict[str, Any]]) -> list[str]:
    """A line for each finding still `pre-existing` on the reviewer's word alone, and for each of `ai-review` that has a work item. Those of `security` are in its own lines."""
    last: dict[tuple[str, str], str] = {}
    for event in events:
        if event["type"] == "claimed":
            last = {}
        elif event["type"] == "blamed":
            last |= {(event["step"], id): lines for lines in (OLD, TOUCHED, UNCHECKED, *BY) for id in event.get(lines, ())}
    filed = {ledger.key(d["step"], d["id"]): d for d in followups.old_faults(engine, run) if d["step"] != "security"}
    if UNCHECKED not in last.values() and not filed:
        return []
    ledgered = ledger.load(engine.store.files(run) / ledger.FILE)
    known = ledgered.values()
    held = [f"{d['step']} {d['id']} pre-existing, in {d['link']}: {d['summary']}" for key, d in filed.items() if ledgered.get(key, {}).get("kind") == "pre-existing"]
    return held + [f"{e['step']} {e['id']} pre-existing, but workshop could not check its lines: {e['summary']}" for e in known if e["kind"] == "pre-existing" and e["outcome"] in ("", "open") and last.get((e["step"], e["id"])) == UNCHECKED]


EVENTS = {
    "blamed": Event(
        "2026-12-24",
        "Workshop checked the findings a review calls `pre-existing`. The list a finding is in says what decided on it, and the first three are the answers of `git blame`. Once a finding and answer in each round.",
        {
            "step": Field("the step's id", mark=ID),
            OLD: Field("the ids whose lines all predate the branch", mark=ID),
            TOUCHED: Field("the ids on a line the branch changed, which became `blocking`", mark=ID),
            UNCHECKED: Field("the ids whose lines workshop couldn't check, which keep their kind", mark=ID),
        },
        {
            BY_TEST: Field("the ids their test decided, or a work item from an earlier round", "2026-12-25", mark=ID),
            BY_LINE: Field("the ids their `Breaks:` line turned `blocking`", "2026-12-25", mark=ID),
            BY_PUBLIC: Field("the ids of the security faults that became `blocking`, as the repo is public", "2026-12-25", mark=ID),
        },
    )
}
