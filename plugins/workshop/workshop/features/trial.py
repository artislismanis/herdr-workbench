"""A step's trial of a second model: the draw, the figures by arm and when a result is overdue a read. See trial.md."""

import re
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

from .. import scoring
from ..events import Event
from ..learn import BUDGET
from ..shadow import claims
from ..stats import _totals

RUNS = 50  # runs of a step since the last read before the doctor warns, for a trial that sets no `runs`
EVENTS = {"trial_read": Event("2026-12-22", "`workshop stats --by-arm` printed the result of the trials, which is logged under `workshop` and `trial`.")}
PASSED = ("PASS", "READY", "DONE", "FIXED", "REPLIED", "REWORK", "TALK", "TALK_LARGE", "RERUN")  # the round did its job
UNGRADED = ("APPROVE", "COMMENT", "REQUEST_CHANGES", "SKIPPED", "", None)  # no pass or fail of the round, as a review verdict judges the PR
STOPPING = ("BLOCKED", "CHANGES_NEEDED", "FAILED", "NOT_SHOWN", "COULD_NOT_RUN", "NEEDS_YOU", "RERUN", "REJECTED")  # a `done` the run can stop after
NOT_ASKING = re.compile(BUDGET + r"|\S+ needs your approval\.\Z|The report needs your go: ")  # a wait for the budget or at a gate
NO_ARM = "No run has an arm yet. Set `trial` on a step: see docs/reference/pipelines.md."


def draw(step: dict[str, Any]) -> dict[str, Any]:
    """The arm a step of a run keeps, as its step events carry it."""
    trial = step["trial"]
    arm = "trial" if scoring.RNG.random() * 100 < trial["share"] else "main"
    return {"arm": arm, "model": trial["model"] if arm == "trial" else step.get("model", ""), "share": trial["share"]}


def rows(events: list[dict[str, Any]], since: str = "", named: Callable[[str, str], tuple[str, str]] = lambda step, model: (step, model)) -> list[dict[str, Any]]:
    """Sums for each step, arm and model, over the runs that drew an arm. `named` renames a step and model, and rows that then match are added up."""
    found: dict[tuple[str, str, str], dict[str, Any]] = {}
    for attempts in claims(events).values():
        for attempt in attempts:
            arms = {e["step"]: (e["arm"], e["model"]) for e in attempt if e["type"] == "step" and "arm" in e}
            mine: dict[str, list[dict[str, Any]]] = {}
            skipped: set[str] = set()
            at = ""  # the step the run is at, for a stop that names none
            for e in attempt:
                if e["type"] == "step":
                    at = e["step"] if e["state"] == "running" or e.get("verdict") in STOPPING else ""
                elif e["type"] in ("sent_back", "passed"):
                    at = ""
                step = at if e["type"] in ("parked", "waiting") and "step" not in e else e.get("step", "")
                if step not in arms:
                    continue
                if e["type"] == "review_skipped":
                    skipped.add(step)  # the `done` after it ran no round
                elif e["type"] == "step" and e["state"] == "done" and step in skipped:
                    skipped.discard(step)
                elif e["type"] in ("step", "spent", "parked", "waiting") and e["at"][:10] >= since:
                    mine.setdefault(step, []).append(e)
            for step, some in mine.items():
                arm, model = arms[step]
                label, model = named(step, model)
                row = found.setdefault((label, arm, model), {"runs": 0, "verdicts": 0, "passed": 0, "stops": 0, "spent": []})
                ended = [e["verdict"] for e in some if e["type"] == "step" and e.get("verdict") not in UNGRADED]
                row["runs"] += 1
                row["verdicts"] += len(ended)
                row["passed"] += sum(verdict in PASSED for verdict in ended)
                row["stops"] += sum(e["type"] == "parked" or e["type"] == "waiting" and not NOT_ASKING.match(e["reason"]) for e in some)
                row["spent"] += [e for e in some if e["type"] == "spent"]
    return [_row(*key, row) for key, row in sorted(found.items())]


def _row(step: str, arm: str, model: str, row: dict[str, Any]) -> dict[str, Any]:
    total = _totals(row.pop("spent"))
    rate = round(row["passed"] / row["verdicts"], 4) if row["verdicts"] else None
    return {"step": step, "arm": arm, "model": model, **row, "pass_rate": rate, "rounds": total["rounds"], "usd": round(total["usd"], 4), "minutes": round(total["minutes"], 1), "unpriced": total["unpriced"]}


def render(found: Iterable[dict[str, Any]]) -> str:
    lines: list[str] = []
    last = ""
    for row in found:
        if row["step"] != last:
            last = row["step"]
            lines.append(last)
        runs = row["runs"]
        rate = "none" if row["pass_rate"] is None else f"{row['pass_rate']:.0%} of {row['verdicts']}"
        unpriced = " plus unpriced" if row["unpriced"] else ""
        lines.append(f"  {row['arm']} {row['model'] or 'default'}: {runs} runs, pass rate {rate}, {row['stops']} stops for you, {row['rounds']} rounds, ${row['usd'] / runs:.2f}{unpriced} and {row['minutes'] / runs:.1f} min a run")
    return "\n".join(lines) or NO_ARM


def overdue(pipelines: list[dict[str, Any]], events: list[dict[str, Any]]) -> dict[str, int]:
    """The runs since the last read of each step still on trial that has passed its number."""
    limits: dict[str, int] = {}
    for step in (step for pipeline in pipelines for step in pipeline["steps"] if "trial" in step):
        limit = step["trial"].get("runs", RUNS)
        limits[step["id"]] = min(limit, limits.get(step["id"], limit))
    read = max((n for n, e in enumerate(events) if e["type"] == "trial_read"), default=-1)
    first: dict[tuple[str, str, int, str], int] = {}  # where each attempt at a run drew each step's arm
    attempt: Counter[tuple[str, str]] = Counter()
    for n, e in enumerate(events):
        run = (e["repo"], e["key"])
        if e["type"] == "claimed":
            attempt[run] += 1
        elif e["type"] == "step" and "arm" in e:
            first.setdefault((*run, attempt[run], e["step"]), n)
    runs = Counter(step for (*_, step), n in first.items() if n > read)
    return {step: runs[step] for step, limit in limits.items() if runs[step] > limit}
