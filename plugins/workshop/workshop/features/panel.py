"""Extra reviewers read a high-risk change beside `ai-review`, and workshop only logs what they find: panel.md."""

import json
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from ..engine import STOPS, Engine
from ..engine_base import CHECK_MODEL, CHECK_ROOM, CHECK_TIMEOUT, CHECK_TOOLS, _effort_and_ttl, _review_files, pack_note, step_prompt
from ..engine_steps import _tags
from ..events import ID, Event, Field
from ..pipeline import contract_text, prompt_text, workflow_choices
from ..review import finding_blocks, findings
from ..shell import ToolError
from ..store import Run
from ..tools import claude_reply, launch_profile, reviewer_settings

STEP = "ai-review"
FIRST = "reviewer-1"  # the step's own agent
OUT = "panel.json"
# What a reviewer is given of the run's folder. No report of a reviewer is one of them.
INPUTS = ("work-item.md", "tasks.md", "answers.md", "context.md", "feedback.md", "qa.md", "evidence.md", "departures.md", "standards.md", "rubric.md", "pack-*.txt")
SAID = re.compile(r"(P\d+) \| (KEEP|DROP|SAME P\d+) \| (\S.*)")


def prompted(engine: Engine, run: Run, step: dict[str, Any]) -> None:
    """Starts the extra reviewers on the first round, on the snapshot `ai-review` was asked to read."""
    if step["id"] != STEP or not step.get("panel") or run.panel or run.on_a_pr:
        return
    run.panel = {"done": True}  # set before anything can fail, so a later round starts none
    work = Path(run.worktree)
    since = engine.tools.fork_point(work, run.base)
    commit = engine.tools.commit_tree(work, run.checking or engine.tools.snapshot(work), since)
    folder = engine.store.root / "panel" / f"{run.repo}--{run.key}" / uuid.uuid4().hex[:8]  # new each time, so a late answer lands nowhere
    engine._keep_earlier(engine.store.files(run) / OUT)
    run.panel = {"folder": str(folder), "since": since, "commit": commit, "started": engine.clock(), "limit": engine._time_limit(run, step), "waiting": {}, "reports": {}, "first": False, "done": False}
    names = {f"reviewer-{number}": model for number, model in enumerate(step["panel"], 2)}
    for name, model in names.items():
        others = [folder / other for other in names if other != name]
        try:
            run.panel["waiting"][name] = {"model": model, "pid": _start(engine, run, step, folder / name, model, others)}
        except STOPS as failed:
            _failed(engine, run, name, f"didn't start: {failed}")
            _stop(engine, run, name)


def _start(engine: Engine, run: Run, step: dict[str, Any], folder: Path, model: str, others: list[Path]) -> int:
    work, inputs, files = folder / "checkout", folder / "in", engine.store.files(run)
    inputs.mkdir(parents=True)
    for pattern in INPUTS:
        for path in files.glob(pattern):
            shutil.copy(path, inputs)
    engine.tools.add_checkout(Path(run.repo_path), work, run.panel["commit"])
    (folder / "prompt.md").write_text(_prompt(engine, run, step, inputs), encoding="utf-8")
    launch = launch_profile(step, work, skills=engine._keeps_skills(run, step), hidden_tests=engine._kept_from(run, step), tags=_tags(run, step))
    effort, _ = _effort_and_ttl(step, False)
    return engine.tools.start_reviewer(folder, work, model, effort, run.base, step.get("mcp", []), launch, run.panel["limit"], [files, *others])


def _prompt(engine: Engine, run: Run, step: dict[str, Any], inputs: Path) -> str:
    """The method of `ai-review`, as the repo or you have it, with a way to answer that writes no file."""
    repo = Path(run.repo_path)
    parts = (prompt_text(step["prompt"], repo, run.repo, own=True), workflow_choices(repo, run.repo), contract_text("panel-review.md", run.repo))
    mine = {"id": "panel", "interactive": True} | {key: step[key] for key in ("rubric",) if key in step}
    fills = {"{run}": str(inputs), "{from}": run.panel["since"], "{standards}": str(inputs / "standards.md"), "{rubric}": str(inputs / "rubric.md")}
    text = step_prompt(run, mine, "\n\n".join(part for part in parts if part), fills)
    return text + "".join(pack_note(str(path)) for path in sorted(inputs.glob("pack-*.txt"))) + "\n"


def step_finished(engine: Engine, run: Run, step: dict[str, Any]) -> None:
    if step["id"] == STEP and run.panel and not run.panel["done"] and not run.panel["first"]:
        _take_first(engine, run, step)


def _take_first(engine: Engine, run: Run, step: dict[str, Any]) -> None:
    run.panel["first"] = True
    report = engine._report(run, step)
    text = report.read_text(encoding="utf-8", errors="replace") if report.exists() else ""
    model = next((e.get("model", "") for e in reversed(engine.store.events(run)) if e["type"] == "spent" and e["step"] == STEP and not e.get("check")), "")
    _take(engine, run, FIRST, text, model or step.get("model", ""))
    saved = engine.store.files(run) / _review_files(step)[1]
    dropped = json.loads(_read(saved) or "[]")  # one with its text was moved out of the findings by the step's own check
    if FIRST in run.panel["reports"]:
        run.panel["reports"][FIRST]["findings"] += [{"kind": "blocking", "summary": one["summary"], "text": one["text"]} for one in dropped if "text" in one]


def _take(engine: Engine, run: Run, name: str, text: str, model: str) -> None:
    if (found := findings(text)) is None:
        _failed(engine, run, name, "left no readable report")
        return
    blocks = finding_blocks(text)
    run.panel["reports"][name] = {"model": model, "findings": [{"kind": f["kind"], "summary": f["summary"], "text": blocks[f["id"]]} for f in found]}


def _failed(engine: Engine, run: Run, name: str, why: str) -> None:
    engine.store.event(run, "check_failed", reason=f"panel: {name} {why}")


def _stop(engine: Engine, run: Run, name: str) -> None:
    """Stops a reviewer that's still at work and removes its checkout."""
    folder = Path(run.panel["folder"]) / name
    one = run.panel["waiting"].get(name)
    if one and not (folder / "exit").exists() and engine.tools.running(one["pid"]):
        engine.tools.stop_command(one["pid"])
    reviewer_settings(folder).unlink(missing_ok=True)  # it holds the token
    _remove(engine, run, folder / "checkout")


def _remove(engine: Engine, run: Run, checkout: Path) -> None:
    if not checkout.exists():
        return
    try:
        engine.tools.remove_checkout(Path(run.repo_path), checkout)
    except STOPS as failed:
        engine.store.event(run, "check_failed", reason=f"panel: {checkout} stays: {failed}")


def attempt_ended(engine: Engine, run: Run) -> None:
    """A drop or a restart: the extra reviewers stop, and nothing they write counts."""
    if run.panel and not run.panel["done"]:
        for name in run.panel["waiting"]:
            _stop(engine, run, name)
        run.panel["done"] = True


def tick_ended(engine: Engine, cfg: dict[str, Any]) -> None:
    for found in engine.store.all():
        if found.panel and not found.panel["done"]:
            run = engine.store.load(found.repo, found.key)
            try:
                _collect(engine, run)
            except STOPS as failed:
                engine.store.event(run, "check_failed", reason=f"panel: {failed}")
                attempt_ended(engine, run)
            engine.save(run)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def _collect(engine: Engine, run: Run) -> None:
    """Takes in each extra reviewer that has ended, and merges once all of them and `ai-review` have."""
    panel = run.panel
    for name, one in list(panel["waiting"].items()):
        folder = Path(panel["folder"]) / name
        ended = (folder / "exit").exists()
        late = _read(folder / "exit").strip() == "124" or not ended and engine.clock() - panel["started"] >= panel["limit"]  # 124 is what `timeout` leaves
        if not (ended or late) and engine.tools.running(one["pid"]):
            continue
        if late and ended:
            engine.tools.stop_command(one["pid"])
        _stop(engine, run, name)
        del panel["waiting"][name]
        if late:
            _failed(engine, run, name, "passed its time limit")
            continue
        try:
            reply = claude_reply(_read(folder / "answer.json"), _read(folder / "log"), one["model"])
        except (ToolError, KeyError, TypeError, AttributeError) as failed:
            _failed(engine, run, name, f"failed: {failed}")
            continue
        _spent(engine, run, reply)
        _take(engine, run, name, reply["result"], reply["model"])
    if panel["waiting"]:
        return
    if not panel["first"]:
        if run.stands != "finished" and run.current and run.current["id"] == STEP:
            return
        _take_first(engine, run, run.pipeline["steps"][run.index_of(STEP)])  # passed by hand, so no step ended
    _merge(engine, run)


def _spent(engine: Engine, run: Run, reply: dict[str, Any]) -> None:
    engine.store.event(run, "spent", step="panel", check=True, panel=True, **{key: value for key, value in reply.items() if key != "result"})


def _merge(engine: Engine, run: Run) -> None:
    run.panel["done"] = True
    reports = run.panel["reports"]
    if not reports:
        return
    every = ((name, finding) for name, report in sorted(reports.items()) for finding in report["findings"])
    raised = {f"P{number}": one for number, one in enumerate(every, 1)}
    try:
        said = _asked(engine, run, raised) if raised else {}
    except (*STOPS, TypeError, AttributeError) as failed:
        engine.store.event(run, "check_failed", reason=f"panel: the merge check failed: {failed}")
        return
    merged = _ranked(raised, said)
    (engine.store.files(run) / OUT).write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    engine.store.event(run, "panel", step=STEP, models={name: report["model"] for name, report in sorted(reports.items())}, findings=[{key: one[key] for key in ("id", "kind", "kept", "reviewers")} for one in merged])


def _asked(engine: Engine, run: Run, raised: dict[str, tuple[str, dict[str, str]]]) -> dict[str, tuple[str, str]]:
    """What one call says of each finding, against the code the reviewers read. Only a clear line counts."""
    repo, since, commit = Path(run.repo_path), run.panel["since"], run.panel["commit"]
    work = Path(run.panel["folder"]) / "check"
    engine.tools.add_checkout(repo, work, commit)
    try:
        diff = engine.tools.patch(repo, since, commit)
        if len(diff) > CHECK_ROOM:
            diff = diff[:CHECK_ROOM] + "\n[The diff is cut off here. Read the files for the rest.]"
        title = _read(engine.store.files(run) / "work-item.md").partition("\n")[0]
        listed = "\n\n".join(f"## {one}, raised by {name}\n\n{finding['text']}" for one, (name, finding) in raised.items())
        # Not prompt_text: a prompt folder in the repo under review mustn't decide how its findings are judged.
        prompt = contract_text("panel-check.md").format(work=work, title=title, files="\n".join(engine.tools.touched(repo, since, commit)), diff=diff, findings=listed)
        reply = engine.tools.claude(prompt, CHECK_MODEL, CHECK_TOOLS, add_dirs=[work], user_settings_only=True, timeout=CHECK_TIMEOUT, tags=_tags(run, {"id": "panel"}))
    finally:
        _remove(engine, run, work)
    _spent(engine, run, reply)
    said: dict[str, list[tuple[str, str]]] = {}
    for line in reply["result"].splitlines():
        if match := SAID.fullmatch(line.strip()):
            said.setdefault(match[1], []).append((match[2], match[3]))
    return {one: lines[0] for one, lines in said.items() if len(lines) == 1}  # two lines aren't a clear answer


def _ranked(raised: dict[str, tuple[str, dict[str, str]]], said: dict[str, tuple[str, str]]) -> list[dict[str, Any]]:
    """One entry for each fault. A repeat only points back, so no two can point at each other."""

    def first(one: str) -> str:
        other = said.get(one, ("", ""))[0].removeprefix("SAME ")
        return first(other) if other in raised and int(other[1:]) < int(one[1:]) else one

    groups: dict[str, list[str]] = {}
    for one in raised:
        groups.setdefault(first(one), []).append(one)
    merged = []
    for one, members in groups.items():
        finding = raised[one][1]
        verdict, reason = said.get(one, ("", "the check gave no clear answer"))
        kind = "blocking" if any(raised[m][1]["kind"] == "blocking" for m in members) else finding["kind"]
        merged.append({"id": one, "kind": kind, "summary": finding["summary"], "reviewers": sorted({raised[m][0] for m in members}), "kept": verdict != "DROP", "reason": reason})
    return sorted(merged, key=lambda one: (not one["kept"], one["kind"] != "blocking", -len(one["reviewers"])))


EVENTS = {
    "panel": Event(
        "2026-12-24",
        "The extra reviewers of a high-risk work item ended, and one check merged what all of them found. Nothing acts on it.",
        {
            "step": Field("the step's id", mark=ID),
            "models": Field("the model of each reviewer that reported, by the reviewer's name"),
            "findings": Field("each merged finding's `id`, `kind`, `kept` and `reviewers`, highest rank first"),
        },
    )
}
