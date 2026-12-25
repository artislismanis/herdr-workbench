"""A done line whose hidden test fails on two proofs in a row gets one check of that test: hidden_check.md."""

import re
from collections import Counter
from pathlib import Path
from typing import Any

from .. import hidden
from ..engine_base import CHECK_MODEL, CHECK_ROOM, CHECK_TIMEOUT, STOPS, Park
from ..events import NAME, NUMBER, Event, Field
from ..pipeline import contract_text
from ..store import Run

ANSWERS = ("test", "code", "test setup", "none")
WRONG = ("test", "test setup")  # the answers that have the test written again
ROW = re.compile(r"(\d+) \| (test setup|test|code) \| (\S.*)", re.IGNORECASE)
REASONS = "rewrite.md"  # in the hidden tests' folder, as a reason may quote a test
SAYS = "The check says"  # starts the line of each reason in it
LEAST_LOG = 2000  # characters of a log that room is held for, before a test counts as fitting
SPARE = 100  # characters of headings around each done line


def judge(engine: Any, run: Run, step: dict[str, Any], failed: dict[int, str]) -> tuple[list[str], dict[int, tuple[str, str]]]:
    """Splits a proof's hidden failures, by the place of each test, into problems for the builder and, by done line, the answer and reason for each test to write again."""
    tests = engine._hidden_tests(run)
    due = {tests[at]["line"]: at for at in failed if engine._line_text(run, tests[at]["line"]) in run.hidden_failed_before}
    answers = _check(engine, run, step, due) if due else {}
    folder = engine.store.files(run) / hidden.FOLDER
    problems, wrong = [], {}
    for at, problem in failed.items():
        number = tests[at]["line"]
        answer, reason = answers.get(number, ("", ""))
        if answer in WRONG:
            wrong[number] = (answer, reason)
            continue
        if answer == "code":
            tasks, work_item = (path.read_text(encoding="utf-8", errors="replace") if (path := engine.store.files(run) / name).exists() else "" for name in ("tasks.md", "work-item.md"))
            if not hidden.quotes(folder, reason, run.hidden_entries, hidden.public_text(tasks, work_item)):
                problem = f"{problem} The fault is in the code: {reason}"
        problems.append(problem)
    return problems, wrong


def _check(engine: Any, run: Run, step: dict[str, Any], due: dict[int, int]) -> dict[int, tuple[str, str]]:
    """One call for all the lines due, so a proof with many of them holds up a tick once. Gives `none` where it has no clear answer."""
    body, asked = _asked(engine, run, due)
    rows: dict[int, list[tuple[str, str]]] = {}
    if asked:
        try:
            # Not prompt_text: a prompt folder in the repo mustn't decide how its tests are judged.
            prompt = contract_text("check-hidden-test.md").replace("{lines}", body)
            reply = engine.tools.claude(prompt, CHECK_MODEL, [], user_settings_only=True, timeout=CHECK_TIMEOUT, tags={"repo": run.repo, "ticket": run.key, "step": step["id"]})
            engine.store.event(run, "spent", step=step["id"], check=True, **{k: v for k, v in reply.items() if k != "result"})
            for line in reply["result"].splitlines():
                if row := ROW.fullmatch(line.strip()):
                    rows.setdefault(int(row[1]), []).append((row[2].lower(), row[3]))
        except (*STOPS, TypeError, AttributeError) as failed:
            engine.store.event(run, "check_failed", reason=f"hidden test check: {type(failed).__name__}")  # its words may quote the prompt, which holds tests
    found = {}
    for number in due:
        said = rows.get(number, []) if number in asked else []
        found[number] = said[0] if len({answer for answer, _ in said}) == 1 else ("none", "")
        engine.store.event(run, "hidden_checked", line=number, answer=found[number][0])
    return found


def _asked(engine: Any, run: Run, due: dict[int, int]) -> tuple[str, set[int]]:
    """What the check is shown, and the done lines whose tests fit in it. Each log keeps its end."""
    files = engine.store.files(run)
    tree, tests = files / hidden.FOLDER / hidden.TREE, engine._hidden_tests(run)
    room = CHECK_ROOM - len(contract_text("check-hidden-test.md"))
    shown: set[str] = set()
    parts: list[tuple[str, str]] = []
    asked = set()
    for number, at in due.items():
        entry = tests[at]
        new = [name for name in dict.fromkeys(entry["files"]) if name not in shown]
        sources = "".join(f"\n\n### File `{name}`\n\n{(tree / name).read_text(encoding='utf-8', errors='replace')}" for name in new)
        head = f"## Done line {number}\n\n{engine._done_text(run, number)}\n\nTest `{entry['test']}`, in {', '.join(f'`{name}`' for name in entry['files'])}.{sources}"
        path = hidden.command_file(files, f"proof-hidden-{at}", "log")
        log = path.read_text(encoding="utf-8", errors="replace").strip() if path.exists() else ""
        cost = len(head) + SPARE + min(len(log), LEAST_LOG)
        if cost > room:
            continue
        room -= cost
        shown.update(new)
        asked.add(number)
        parts.append((head, log))
    spare = room + sum(min(len(log), LEAST_LOG) for _, log in parts)
    kept = [""] * len(parts)
    for done, i in enumerate(sorted(range(len(parts)), key=lambda i: len(parts[i][1]))):  # the short logs first, so what they leave goes to the long ones
        log = parts[i][1]
        take = min(len(log), spare // (len(parts) - done))
        kept[i] = log[len(log) - take :]
        spare -= take
    return "\n\n".join(f"{head}\n\n### Output of its run\n\n{log or '(there is no output)'}" for (head, _), log in zip(parts, kept)), asked


def rewrite(engine: Any, run: Run, step: dict[str, Any], wrong: dict[int, tuple[str, str]], owed: bool) -> None:
    """Sends the run to the writer of the hidden tests, which uses no round. A line it has had written again stops the run instead."""
    texts = {number: engine._line_text(run, number) for number in wrong}
    folder = engine.store.files(run) / hidden.FOLDER
    said = "\n\n".join(f"## Done line {number}\n\n{texts[number]}\n\n{SAYS} `{answer}` is at fault: {reason}" for number, (answer, reason) in wrong.items())
    (folder / REASONS).write_text(f"# Tests to write again\n\n{said}\n", encoding="utf-8")
    if twice := [engine._done_line(run, number) for number in wrong if texts[number] in run.hidden_rewrites]:
        name = f"{run.repo}/{run.key}"
        raise Park(
            f"The check says a hidden test is wrong again, after workshop had it written again: {'; '.join(twice)}. Workshop writes none twice. "
            f"Why is in `{folder / REASONS}`. `workshop send-to {name} {hidden.STEP}` has the tests written again. {engine._failed_so_far(run)}",
            "failed",
        )
    run.hidden_rewrites += texts.values()
    run.hidden_rewriting, run.hidden_owed = list(texts.values()), owed
    run.hidden_red = [red for red in run.hidden_red if red["line"] not in run.hidden_rewriting]  # a pass may still take the rest
    run.step, run.phase, run.next_prompt, run.sent_back = run.index_of(hidden.STEP), "", "", ""


def pending(folder: Path) -> bool:
    """Whether a test the check found wrong has yet to be written again."""
    return (folder / REASONS).exists()


def writer_done(folder: Path, tasks: str, passed: bool) -> None:
    """A rewrite a person passes stays unfinished, so `proof` puts the last set back."""
    if passed and pending(folder):
        return
    hidden.finish(folder, tasks)
    if not (folder / hidden.UNFINISHED).exists():
        (folder / REASONS).unlink(missing_ok=True)


def restore(folder: Path) -> None:
    """For `proof`: a rewrite that never finished would leave it no hidden test to run."""
    if pending(folder) and (folder / hidden.UNFINISHED).exists():
        hidden.put_back(folder)


def attempt_ended(engine: Any, run: Run) -> None:
    (engine.store.files(run) / hidden.FOLDER / REASONS).unlink(missing_ok=True)


def repeated(folder: Path, report: str, public: str) -> list[str]:
    """A problem for each text of the writer, which the builder can read, that gives away a test or a reason of the check."""
    path = folder / REASONS
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    reasons = [line.split(": ", 1)[1] for line in lines if line.startswith(SAYS)]
    found = []
    if any(reason in report for reason in reasons):
        found.append(f"The report repeats a reason from `{path}`. The builder reads the report, so take it out.")
    entries = hidden.entries(folder) or []
    for entry in entries:
        if (own := entry.get("reason")) and (any(reason in own for reason in reasons) or hidden.quotes(folder, own, entries, public)):
            found.append(f"The reason for done line {entry['line']} in `{folder / hidden.MANIFEST}` quotes `{REASONS}`, a test or its output, or names one. The builder reads it, so take that out.")
    return found


def forget(run: Run) -> None:
    """For a person who has the tests written again, or changes a done line."""
    run.hidden_failed_before, run.hidden_rewriting, run.hidden_owed = [], [], False


def figures(events: list[dict[str, Any]]) -> dict[str, int]:
    found = Counter(e["answer"] for e in events if e["type"] == "hidden_checked")
    return {answer: found[answer] for answer in ANSWERS if found[answer]}


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"hidden_checks": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = [f"  {answer}: {n}" for answer, n in figures(events).items()]
    return ["Checks of a hidden test that failed twice, by answer:", *found] if found else []


EVENTS = {
    "hidden_checked": Event(
        "2026-12-25",
        "A done line's hidden test failed on two proofs in a row, so it was checked. One for each line.",
        {"line": Field("the number of the done line", mark=NUMBER), "answer": Field("`test`, `code` or `test setup`, or `none` where the check gave no clear one", mark=NAME)},
    )
}
