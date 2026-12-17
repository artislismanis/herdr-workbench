"""where.md: what a fresh agent needs to pick a run up from its folder. Only the engine writes it, from the run's own copy of its pipeline and the last result it kept."""

from pathlib import Path
from typing import Any

from .pipeline import FAILS
from .store import Run

WHERE = "where.md"
REASON = 400  # a waiting run's reason can be a whole brief


def _end(run: Run) -> int:
    return run.until or len(run.pipeline["steps"])


def _next(run: Run, at: int) -> str:
    steps = run.pipeline["steps"]
    return steps[at + 1]["id"] if at + 1 < _end(run) else "the end of the run"


def _used(run: Run, step: dict[str, Any], rule: dict[str, Any]) -> str:
    return f"{run.loops.get(step['id'], 0)} of {rule['max']} used"


def _route(run: Run, step: dict[str, Any], rule: dict[str, Any] | None) -> str:
    """Where one result of a step goes, as `_follow` takes it."""
    if rule is None:
        return f"goes on to {_next(run, run.index_of(step['id']))}"
    if "park" in rule:
        return "parks the run, and a person decides"
    if "hand" in rule:
        return f"waits for a person, in a step called {step['id']}-by-hand"
    if "wait" in rule:
        return f"runs {step['id']} again after a wait ({_used(run, step, rule)})"
    ends = f", and the run ends after {rule['last']}" if "last" in rule else ""
    if "goto" not in rule:
        return f"ends the run after {rule['last']}"
    if run.index_of(rule["goto"]) <= run.index_of(step["id"]):
        return f"goes back to {rule['goto']} ({_used(run, step, rule)}){ends}"
    return f"skips ahead to {rule['goto']}{ends}"


def _sent_back(run: Run, step: dict[str, Any]) -> str:
    sender = next((s for s in run.pipeline["steps"] if s["id"] == run.sent_back), None)
    rule = next((r for r in (sender or {}).get("then", {}).values() if r.get("goto") == step["id"] and "max" in r), None)
    return f"Sent back by {run.sent_back}" + (f", round {run.loops.get(run.sent_back, 0)} of {rule['max']}" if rule else "") + "." if sender else ""


def _ran(run: Run) -> int:
    """How many steps from the start have run at least once: all before the current one, and a sender sent work back from further on."""
    sender = next((at for at, s in enumerate(run.pipeline["steps"]) if s["id"] == run.sent_back), -1)
    return max(run.step, sender + 1)


def text(run: Run, folder: Path) -> str:
    steps = run.pipeline["steps"]
    step = run.current
    reason = " ".join(run.reason.replace(f"{folder}/", "").replace(str(folder), "the run folder").split())[:REASON]
    lines = ["# Where this run stands", "", f"Pipeline `{run.pipeline.get('name', '')}`, its steps in order:", ""]
    for at, one in enumerate(steps):
        lines.append(f"{at + 1}. `{one['id']}`" + (" <- the run is here" if one is step else " (this run stops before it)" if at >= _end(run) else ""))
    lines.append("")
    if step is None:
        lines.append("Now: finished. No step is left to run.")
    else:
        state = "finished" if run.status == "done" else "parked" if run.status == "parked" else "waiting for a person" if run.status == "waiting" else "working" if run.phase == "prompted" else "not started"
        lines.append(f"Now: `{step['id']}`, {state}.")
        if reason and run.status in ("parked", "waiting"):
            lines.append(f"Why: {reason}")
        if run.sent_back and (note := _sent_back(run, step)):
            lines.append(note)
    ran = run.pipeline["steps"][: _ran(run)]
    if step is not None and ran:
        lines.append("Already run: " + ", ".join(f"`{s['id']}`" for s in ran) + ".")
    later = [s["id"] for s in steps[_ran(run) : _end(run)]]
    if step is not None and later:
        lines.append("Not run yet: " + ", ".join(f"`{one}`" for one in later) + ".")
    lines.append(f"Last result: `{run.last[0]}` {run.last[1]}." if run.last else "Last result: none yet.")
    if step is not None:
        lines += ["", f"Where each result of `{step['id']}` goes:", ""]
        verdicts = step.get("verdict") or FAILS.get(step["kind"], [])
        lines += [f"- {verdict}: {_route(run, step, step.get('then', {}).get(verdict))}" for verdict in verdicts]
        if not step.get("verdict"):
            lines.append(f"- any other result: goes on to {_next(run, run.step)}")
        if run.status == "parked":
            lines += ["", f"A person retries from the board, which runs `{step['id']}` again, or answers the stop another way."]
    return "\n".join(lines) + "\n"


def write(folder: Path, run: Run) -> None:
    """Rewritten whenever the text differs from the file, so what anyone else wrote there doesn't outlive the next save."""
    file, new = folder / WHERE, text(run, folder)
    if not file.exists() or file.read_text(encoding="utf-8") != new:
        file.write_text(new, encoding="utf-8")
