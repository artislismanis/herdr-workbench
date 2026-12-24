"""where.md: what a fresh agent needs to pick a run up from its folder. Only the engine writes it, from the run's own copy of its pipeline and the last result it kept."""

from pathlib import Path
from typing import Any

from .pipeline import FAILS
from .store import Run

WHERE = "where.md"
REASON = 400  # a waiting run's reason can be a whole brief


def _end(run: Run) -> int:
    return run.until or len(run.pipeline["steps"])


def _next(run: Run, at: int, paired: bool = False) -> str:
    """The step after `at`. `paired` asks from the two reviews, after which the run skips a conflict fix."""
    for one in run.pipeline["steps"][at + 1 : _end(run)]:
        if not (run.leaves_out(one) or paired and run.base_tip and one.get("clash")):
            return one["id"]
    return "the end of the run"


def _spent(run: Run, step: dict[str, Any], rule: dict[str, Any]) -> bool:
    """The engine parks once a route has been taken more than `max` times."""
    return run.loops.get(step["id"], 0) >= rule["max"]


def _used(run: Run, step: dict[str, Any], rule: dict[str, Any]) -> str:
    return f"{run.loops.get(step['id'], 0)} of {rule['max']} used"


PARKS = "parks the run, and a person decides"


def _route(run: Run, step: dict[str, Any], verdict: str, rule: dict[str, Any] | None) -> str:
    """Where one result of a step goes, with what the other reviewer still has to do."""
    pair = run.reviewers()
    if not pair or not run.paired(step):
        return _plain(run, step, verdict, rule)
    other = pair[1] if step["id"] == pair[0]["id"] else pair[0]
    mine, theirs = run.read_state(step, verdict), run.read_state(other)
    states = [(one, mine if one["id"] == step["id"] else theirs) for one in pair]
    move, who = run.after_reviews(states, (step["id"], verdict))  # files aren't looked at, hence "where it must"
    if move == "read":
        which = "reads before anything goes back or stops" if rule else "still has to read"
        return f"goes on to {other['id']}, which {which}"
    if other in who:
        return f"leads to what {other['id']} asked for, which is still held" + (", with these findings" if step in who else "")
    caveat = f", though {other['id']} reads first where it must" if theirs == "current" else ""
    if move == "on":
        return f"goes on to {_next(run, run.index_of(pair[1]['id']), paired=True)}{caveat}"
    return _plain(run, step, verdict, rule) + caveat


def _plain(run: Run, step: dict[str, Any], verdict: str, rule: dict[str, Any] | None) -> str:
    """Where one result of a step goes, as `_follow` takes it, and as the other kinds of step take it with no rule."""
    if rule is None:
        stops = step["kind"] in FAILS or (step["kind"] == "command" and verdict == "FAILED")  # these park where an agent's verdict goes on
        return PARKS if stops else f"goes on to {_next(run, run.step)}"
    if "park" in rule:
        return PARKS
    if "hand" in rule:
        return f"waits for a person, in a step called {step['id']}-by-hand"
    if "wait" in rule:
        return PARKS + f", as all {rule['max']} tries are used" if _spent(run, step, rule) else f"runs {step['id']} again after a wait ({_used(run, step, rule)})"
    ends = f", and the run ends after {rule['last']}" if "last" in rule else ""
    if "goto" not in rule:
        return f"ends the run after {rule['last']}"
    if rule["goto"] not in [s["id"] for s in run.pipeline["steps"]]:
        return f"would go to {rule['goto']}, which this pipeline doesn't have"
    if run.index_of(rule["goto"]) <= run.step:
        if _spent(run, step, rule):
            return PARKS + f", as all {rule['max']} rounds are used"
        return f"goes back to {rule['goto']} ({_used(run, step, rule)}){ends}"
    return f"skips ahead to {rule['goto']}{ends}"


def _opened(run: Run, step: dict[str, Any]) -> list[str]:
    """What opening the PR does, which the engine decides in code and no rule."""
    ids = [s["id"] for s in run.pipeline["steps"]]
    lines = [f"- the PR opens: goes on to {_next(run, run.step)}"]
    if "pr-text" in ids:
        lines.append(f"- the PR text is refused: " + (PARKS + ", as its round is used" if run.loops.get(step["id"], 0) >= 1 else "goes back to pr-text (0 of 1 used)"))
    if "implement" in ids:
        left = run.loops.get(step["id"], 0)
        lines.append("- a commit check refuses the work: " + (PARKS + ", as all 2 rounds are used" if left >= 2 else f"goes back to implement ({left} of 2 used)"))
    return lines


def _sent_back(run: Run) -> str:
    senders = [s for s in run.pipeline["steps"] if s["id"] == run.reworking[0]]
    if not senders:
        return ""
    sender = senders[0]
    rule = next((r for s in senders for r in s.get("then", {}).values() if r.get("goto") == run.reworking[1] and "max" in r), None)  # a clash fix adds a second `qa`
    done = int(run.reworking[2]) if len(run.reworking) > 2 and run.reworking[2] else run.loops.get(sender["id"], 0)  # kept with the sender, as a person stepping in clears the count
    return f"Sent back by {' and '.join(run.sent_by(sender['id']))}" + (f", round {done} of {rule['max']}" if rule and done else "") + "."


def state(run: Run) -> str:
    if run.status in ("done", "parked"):
        return "finished" if run.status == "done" else "parked"
    if run.status == "waiting":
        return "waiting for a person"
    if run.queued_at:
        return "waiting for a free slot"
    if run.wake_at:
        return "waiting to run again later"
    return "working" if run.phase else "not started"  # the phases between are a step under way: prompted, a check running, a push watched


def text(run: Run, folder: Path) -> str:
    steps = run.pipeline["steps"]
    step = run.current
    reason = " ".join(run.reason.replace(f"{folder}/", "").replace(str(folder), "the run folder").split())[:REASON]
    lines = ["# Where this run stands", "", f"Pipeline `{run.pipeline.get('name', '')}`, its steps in order:", ""]
    for at, one in enumerate(steps):
        lines.append(f"{at + 1}. `{one['id']}`" + (" <- the run is here" if one is step else " (this run stops before it)" if at >= _end(run) else ""))
    lines.append("")
    if step is None:
        if run.status in ("parked", "waiting"):
            lines += [f"Now: no step is left to run, but the run is {state(run)}.", f"Why: {reason}"]
        else:
            lines.append("Now: finished. No step is left to run.")
    else:
        lines.append(f"Now: `{step['id']}`, {state(run)}.")
        if reason and run.status in ("parked", "waiting"):
            lines.append(f"Why: {reason}")
        if run.reworking and (note := _sent_back(run)):
            lines.append(note)
    started = bool(run.phase) or run.status in ("waiting", "parked") or bool(run.wake_at)  # a step under way, stopped partway or waiting has begun
    kept = run.kept()
    ran = [s["id"] for s in steps if s["id"] in kept]
    later = [s["id"] for s in steps[: _end(run)] if s["id"] not in kept and not (s is step and started)]
    writers = [s["id"] for s in steps[: _end(run)] if s["kind"] == "agent" and not s.get("read_only")]
    if step is not None and ran:
        lines.append("Already run: " + ", ".join(f"`{one}`" for one in ran) + ".")
    if step is not None and later:
        lines.append("Not run yet: " + ", ".join(f"`{one}`" for one in later) + ".")
    if step is not None and writers and not any(one in kept or step["id"] == one and started for one in writers):
        lines.append(f"Nothing has been built yet: `{writers[0]}` hasn't started, so the code is as the run found it.")
    lines.append(f"Last result: `{run.last[0]}` {run.last[1]}." if run.last else "Last result: not kept for this run." if kept else "Last result: none yet.")
    if step is not None:
        lines += ["", f"Where each result of `{step['id']}` goes:", ""]
        verdicts = step.get("verdict") or FAILS.get(step["kind"], [])
        lines += [f"- {verdict}: {_route(run, step, verdict, step.get('then', {}).get(verdict))}" for verdict in verdicts]
        if step["kind"] == "draft_pr":
            lines += _opened(run, step)
        elif not step.get("verdict"):
            lines.append(f"- any other result: goes on to {_next(run, run.step)}")
        if run.status == "parked":
            lines += ["", f"A person retries from the board, which runs `{step['id']}` again, or answers the stop another way."]
    return "\n".join(lines) + "\n"


def write(folder: Path, run: Run) -> None:
    """Rewritten whenever the text differs from the file, so what anyone else wrote there doesn't outlive the next save."""
    file, new = folder / WHERE, text(run, folder)
    if not file.exists() or file.read_text(encoding="utf-8") != new:
        file.write_text(new, encoding="utf-8")
