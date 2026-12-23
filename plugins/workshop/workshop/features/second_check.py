"""Workshop starts the second check of a medium or high risk PR, and the tick lands it only where that says safe: second_check.md."""

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..engine import STOPS, Engine, Park
from ..engine_base import MERGING, SECOND_CHECK
from ..launch import begin_check, no_room
from ..pipeline import RISKS, PipelineError
from ..store import Run
from ..without_me import landing

RISKS_LISTED = ("medium", "high")
SENDER = "second-check"  # who a send-back is from, which is no step of the pipeline it goes back into


def check_config(cfg: Mapping[str, Any]) -> str:
    for name, repo in cfg.get("repos", {}).items():
        found = repo.get("second_check", [])
        if not isinstance(found, list) or any(risk not in RISKS_LISTED for risk in found):
            return f'repos.{name}.second_check is a list that takes "medium" and "high"'
    return ""


def listed(cfg: Mapping[str, Any], name: str) -> list[str]:
    return cfg.get("repos", {}).get(name, {}).get("second_check", [])


def covers_cell(cfg: Mapping[str, Any], name: str, cell: str) -> bool:
    return cell.partition("-")[2] in listed(cfg, name)


def covers(engine: Engine, cfg: Mapping[str, Any], run: Run) -> bool:
    """Whether the run's PR gets a second check: by the highest risk it has been given, or because a merge found it needs one."""
    if not (wanted := listed(cfg, run.repo)):
        return False
    if run.check_due:
        return True
    found = [risk for risk in (run.cell.partition("-")[2], run.risk, engine.store.rated(run.repo, run.key)) if risk in RISKS]
    return bool(found) and max(found, key=RISKS.index) in wanted


def holds(engine: Engine, run: Run, head: str) -> str:
    """Why a merge with no person still waits for the second check of head, or nothing."""
    if any(r.repo == run.repo and r.check_of == run.key and not r.landed for r in engine.store.all()):
        return "its second check hasn't ended"
    try:
        text = (engine.store.files(run) / SECOND_CHECK).read_text(encoding="utf-8")
    except FileNotFoundError:
        return "it has no second check yet"
    except (OSError, UnicodeError) as failed:
        return f"its {SECOND_CHECK} can't be read: {failed}"
    said, commit = re.search(r"^Verdict: (safe|not safe)$", text, re.MULTILINE), re.search(r"^Commit: (\S+)$", text, re.MULTILINE)
    if not said or not commit:
        return f"its {SECOND_CHECK} can't be read"
    if commit[1] != head:
        return "its second check is of another commit"
    if said[1] != "safe":
        return "its second check says not safe"
    # The builder can write in the run folder, so the file alone proves nothing.
    if (run.checked.get("head"), run.checked.get("verdict")) != (head, "safe"):
        return f"its {SECOND_CHECK} isn't what workshop recorded"
    return ""


def refusal(engine: Engine, cfg: Mapping[str, Any], name: str, url: str) -> str:
    """Why a merge with no person waits on a not safe, or nothing. Only a later safe lifts it."""
    if not listed(cfg, name):
        return ""
    unsafe = {run.pr for run in engine.store.all() if run.repo == name and run.checked.get("verdict") == "not safe"}
    for layer in landing(engine, url):  # GitHub merges the PRs below this one along with it
        if layer in unsafe:
            return f"{layer} waits for you: its second check says not safe. Press M on the board, or run workshop merge in your own terminal."
    return ""


def watched(engine: Engine, cfg: Mapping[str, Any]) -> list[str]:
    """The PRs whose head the tick reads for this, so it can ask in one batch."""
    return [run.pr for run in engine.store.all() if run.pr and _delivers(run) and covers(engine, cfg, run)]


def tick_reviews(engine: Engine, cfg: dict[str, Any]) -> None:
    """Ends the checks left behind, sends back what one found, and starts those due. A fault costs that run's check alone."""
    _end_stale(engine)
    for found in engine.store.all():
        run = engine.store.load(found.repo, found.key)
        try:
            if run.checked.get("verdict") == "not safe" and not run.checked.get("acted"):
                _send_back(engine, run)
            if _delivers(run) and covers(engine, cfg, run):
                _start(engine, cfg, run)
        except (Park, PipelineError, *STOPS) as failed:
            engine.store.event(run, "check_failed", reason=f"second check: {failed}")


def _delivers(run: Run) -> bool:
    return bool(run.worktree) and not (run.on_a_pr or run.preparing or run.sweeping or run.analysing or run.independent or run.landed or run.merged_by)


def _past_reviews(run: Run) -> bool:
    ids = [step["id"] for step in run.pipeline["steps"]]
    last = next((ids.index(review) for review in ("security", "ai-review") if review in ids), len(ids))
    return run.status == "done" or run.step > last


def _due(engine: Engine, run: Run) -> str:
    """The commit a check would read now: the PR's head once it's pushed, else the branch with everything committed."""
    steps = run.pipeline["steps"]
    drafted = next((at for at, step in enumerate(steps) if step["kind"] == "draft_pr"), len(steps))
    if run.pr and (run.status == "done" or run.step > drafted):
        health = engine.tools.health(run.pr)
        return health["head"] if health["state"] == "OPEN" else ""
    work = Path(run.worktree)
    return "" if run.proof_laid or engine.tools.changes(work) else engine.tools.head(work)


def _start(engine: Engine, cfg: dict[str, Any], run: Run) -> None:
    if not _past_reviews(run) or not (head := _due(engine, run)) or head == run.check_tried:
        return
    pending = engine.store.read(MERGING).get(run.pr)
    if pending and head != (pending.get("fixed") or pending["approved"]):  # the waiting merge brought the base in, and its check still holds
        return
    live = [r for r in engine.store.all() if r.repo == run.repo and r.check_of == run.key and not r.landed]
    if any(check.status == "running" for check in live) or no_room(engine, cfg):
        return
    for check in live:  # stopped on an older commit
        engine._drop(check, "The branch has a new commit.", person=False)
    run.check_tried = head  # before the start, so one that fails isn't tried again every tick
    engine.save(run)
    print(f"{run.repo}: starting the second check of {run.key} at {head[:7]}")
    try:
        begin_check(engine, cfg, run, head)
    except (Park, PipelineError, *STOPS) as failed:
        engine.store.event(run, "check_failed", reason=f"The second check didn't start: {failed}")
        engine.tools.notify(f"Workshop: the second check of {run.key} didn't start", f"{failed} {run.pr}")


def _end_stale(engine: Engine) -> None:
    """A check ends with the run it reads, and where that run goes back to work."""
    for check in engine.store.all():
        if not check.check_of or check.landed:
            continue
        run = engine.store.load(check.repo, check.check_of) if engine.store.exists(check.repo, check.check_of) else None
        over = not run or run.landed or run.merged_by or run.begun > check.begun
        if run and not over:
            if _past_reviews(run):
                continue
            run.check_tried = ""  # so the same commit is checked again once the reviews pass
            engine.save(run)
        engine._drop(check, "The run it checks is over." if over else "The run it checks went back to work.", person=False)


def _send_back(engine: Engine, run: Run) -> None:
    """A not safe goes to implement, counted against the cell's rounds. It waits while anything else may write in the checkout."""
    steps = run.pipeline["steps"]
    ids = [step["id"] for step in steps]
    health = engine.tools.health(run.pr) if run.pr and not (run.landed or run.merged_by) else None
    if run.landed or run.merged_by or "implement" not in ids or health and (health["state"] != "OPEN" or not health["draft"]):
        run.checked = run.checked | {"acted": "told"}
        engine.save(run)
        engine._notify(run, "isn't safe", f"The second check says not safe at {run.checked['head'][:7]}, and nothing is sent back. {run.pr}\n\n{run.checked['findings']}")
        return
    if run.status not in ("running", "done") or run.queued_at or engine.writer_on(run) or (engine.store.files(run) / "rework.md").exists():
        return
    step = run.current
    if run.status == "running" and (run.step <= ids.index("implement") or run.phase == "prompted" and step["kind"] == "agent" and not step.get("fresh")):
        return  # the run's own agent can't be stopped, so it ends its step first
    if run.status == "done":
        if not steps[ids.index("implement")].get("fresh") and engine.tools.agent_status(run.agent) in ("working", "blocked"):  # a fresh builder needn't wait: second_check.md
            return
        engine._cost_self_review(run)
        engine._lose_go(run, "was sent back by its second check")
        engine._move(run, "working")
    if run.command_pid:
        engine.tools.stop_command(run.command_pid)
        run.command_pid, run.preflighting = 0, False
    engine._restore_proof(run)
    engine._let_go(run, keep=False)
    engine._end_wait(run)
    run.checked = run.checked | {"acted": "sent"}
    run.status, run.reason, run.wake_at, run.your_turn = "running", "", 0.0, False
    most = next((s["then"]["CHANGES_NEEDED"]["max"] for s in steps if s["id"] in ("security", "ai-review") and "CHANGES_NEEDED" in s.get("then", {})), 2)
    rule = {"goto": "implement", "max": most, "prompt": "fix-check.md"}
    try:
        engine._follow(run, {"id": SENDER, "kind": "agent"}, rule, "NOT_SAFE", f"See {engine.store.files(run) / SECOND_CHECK}.")
    except Park as stop:
        run.step, run.phase, run.next_prompt = run.index_of("implement"), "", rule["prompt"]  # where a retry goes on
        engine._park(run, str(stop))
    engine.save(run)
    engine.advance(run)
