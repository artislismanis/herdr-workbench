"""A step's trial of a second model or prompt: the draw, the figures by arm and when a result is overdue a read. See trial.md."""

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from typing import Any

from .. import scoring
from ..events import ID, NAME, REASON, Event, Field
from ..learn import BUDGET
from ..shadow import claims
from ..stats import _totals

RUNS = 50  # runs of a step since the last read before the doctor warns, for a trial that sets no `runs`
EVENTS = {"trial_read": Event("2026-12-22", "`workshop stats --by-arm` printed the result of the trials, which is logged under `workshop` and `trial`."),
          "trial_start_failed": Event("2026-12-22", "A trial start failed, so the run took the main arm for that step.", {"step": Field("the step on trial", mark=ID), "model": Field("the trial model", mark=NAME, sent_as="arm_model"), "reason": REASON}),
          "trial_left": Event("2026-12-23", "A run left the trial of a step for good, so it counts for neither arm.", {"step": Field("the step on trial", mark=ID), "reason": REASON})}
PASSED = ("PASS", "READY", "DONE", "FIXED", "REPLIED", "REWORK", "TALK", "TALK_LARGE", "RERUN")  # the round did its job
UNGRADED = ("APPROVE", "COMMENT", "REQUEST_CHANGES", "SKIPPED", "", None)  # no pass or fail of the round, as a review verdict judges the PR
STOPPING = ("BLOCKED", "CHANGES_NEEDED", "FAILED", "NOT_SHOWN", "COULD_NOT_RUN", "NEEDS_YOU", "RERUN", "REJECTED")  # a `done` the run can stop after
LATER = ("second_checks", "second_check_bugs", "ci_failures", "follow_up_fixes")  # the bugs found after the review, and the PRs checked
NOT_ASKING = re.compile(BUDGET + r"|\S+ needs your approval\.\Z|The report needs your go: ")  # a wait for the budget or at a gate
NO_ARM = "No run has an arm yet. Set `trial` on a step: see docs/reference/pipelines.md."


def draw(step: dict[str, Any]) -> dict[str, Any]:
    """The arm a step of a run keeps, as its step events carry it."""
    trial = step["trial"]
    arm = "trial" if scoring.RNG.random() * 100 < trial["share"] else "main"
    return {"arm": arm, "model": (arm == "trial" and trial.get("model")) or step.get("model", ""), "share": trial["share"]}


def no_round(e: dict[str, Any], skipped: set[str]) -> bool:
    """Whether `e` tells of a skipped review, which ran no round: the notice, or the `done` after it."""
    if e["type"] == "review_skipped":
        skipped.add(e["step"])
    elif e["type"] == "step" and e["state"] == "done" and e["step"] in skipped:
        skipped.discard(e["step"])
    else:
        return False
    return True


def tally(row: dict[str, Any], events: list[dict[str, Any]]) -> None:
    """Adds one run to a row's sums: its rounds with a verdict, those that passed and what they spent."""
    ended = [e["verdict"] for e in events if e["type"] == "step" and e.get("verdict") not in UNGRADED]
    row["runs"] += 1
    row["verdicts"] += len(ended)
    row["passed"] += sum(verdict in PASSED for verdict in ended)
    row["spent"] += [e for e in events if e["type"] == "spent"]


def rows(events: list[dict[str, Any]], since: str = "", named: Callable[[str, str], tuple[str, str]] = lambda step, model: (step, model)) -> list[dict[str, Any]]:
    """Sums for each step, arm and model, over the runs that drew an arm. `named` renames a step and model, and rows that then match are added up."""
    found: dict[tuple[str, str, str], dict[str, Any]] = {}

    def row(step: str, arm: str, model: str) -> dict[str, Any]:
        label, model = named(step, model)
        return found.setdefault((label, arm, model), {"runs": 0, "verdicts": 0, "passed": 0, "stops": 0, "failed_starts": 0, **dict.fromkeys(LATER, 0), "spent": []})

    builds: dict[int, tuple[tuple[str, str, str], ...]] = {}  # by the event that opened or rebuilt a PR, its run's rows
    for attempts in claims(events).values():
        for attempt in attempts:
            left = {e["step"] for e in attempt if e["type"] == "trial_left"}  # whenever it left, so `since` doesn't matter
            arms: dict[str, tuple[str, str]] = {}  # the arm in force for each step, from its first one on
            for e in attempt:
                if e["type"] == "step" and "arm" in e and e["step"] not in left:
                    arms.setdefault(e["step"], (e["arm"], e["model"]))
            mine: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
            skipped: set[str] = set()
            at = ""  # the step the run is at, for a stop that names none
            for e in attempt:
                if e["type"] == "step":
                    at = e["step"] if e["state"] == "running" or e.get("verdict") in STOPPING else ""
                    if "arm" in e and e["step"] not in left:
                        arms[e["step"]] = (e["arm"], e["model"])
                elif e["type"] in ("sent_back", "passed"):
                    at = ""
                elif e["type"] == "trial_start_failed" and e["step"] not in left and e["at"][:10] >= since:
                    row(e["step"], "trial", e["model"])["failed_starts"] += 1
                step = at if e["type"] in ("parked", "waiting") and "step" not in e else e.get("step", "")
                if step not in arms:
                    continue
                if not no_round(e, skipped) and e["type"] in ("step", "spent", "parked", "waiting") and e["at"][:10] >= since:
                    mine.setdefault((step, *arms[step]), []).append(e)
            drawn = tuple((step, *arm) for step, arm in arms.items())
            builds.update({id(e): drawn for e in attempt if e["type"] == "step" and e.get("pr")})
            if failed := sum(e["type"] == "step" and e["step"] == "ci" and e.get("verdict") == "FAILED" and e["at"][:10] >= since for e in attempt):
                for key in drawn:
                    row(*key)["ci_failures"] += failed
            for key, some in mine.items():
                sums = row(*key)
                tally(sums, some)
                sums["stops"] += sum(e["type"] == "parked" or e["type"] == "waiting" and not NOT_ASKING.match(e["reason"]) for e in some)
    built: dict[tuple[str, str], tuple[tuple[str, str, str], ...]] = {}  # by PR, the rows of the run that had last built it by now
    numbered: dict[tuple[str, str], tuple[str, str]] = {}
    checked: defaultdict[tuple[tuple[str, str], tuple[tuple[str, str, str], ...]], set[tuple[str, str]]] = defaultdict(set)  # the second check's blocking findings
    fixes: set[tuple[tuple[str, str], tuple[tuple[str, str, str], ...], str]] = set()
    early: list[dict[str, Any]] = []  # a second check can end before its PR is open
    for e in events:
        if id(e) in builds:
            pr = (e["repo"], e["pr"])
            built[pr], numbered[e["repo"], "rev-" + e["pr"].rsplit("/", 1)[-1]] = builds[id(e)], pr
            numbered[e["repo"], "check-" + e["key"]] = pr
        elif e["at"][:10] < since:
            continue
        elif e["type"] == "independent_verdict" and (pr := numbered.get((e["repo"], e["key"]))):
            checked[pr, built[pr]].update((e["head"], id_) for id_ in e["blocking"])  # each head has a fresh reviewer, who starts again at F1
        elif e["type"] == "independent_verdict":
            early.append(e)
        elif e["type"] == "followed_up" and (pr := (e["repo"], e["pr"])) in built:
            fixes.add((pr, built[pr], e["fix"]))
    for e in early:
        if pr := numbered.get((e["repo"], e["key"])):
            checked[pr, built[pr]].update((e["head"], id_) for id_ in e["blocking"])
    for (_, drawn), bugs in checked.items():
        for key in drawn:
            row(*key)["second_checks"] += 1
            row(*key)["second_check_bugs"] += len(bugs)
    for _, drawn, _ in fixes:
        for key in drawn:
            row(*key)["follow_up_fixes"] += 1
    return [_row({"step": step, "arm": arm, "model": model}, sums) for (step, arm, model), sums in sorted(found.items())]


def _row(names: dict[str, str], row: dict[str, Any]) -> dict[str, Any]:
    total = _totals(row.pop("spent"))
    rate = round(row["passed"] / row["verdicts"], 4) if row["verdicts"] else None
    return {**names, **row, "pass_rate": rate, "rounds": total["rounds"], "usd": round(total["usd"], 4), "minutes": round(total["minutes"], 1), "unpriced": total["unpriced"]}


def figures(row: dict[str, Any]) -> tuple[str, str]:
    """A row's pass rate, then its cost and time, as its line of text says them."""
    rate = "none" if row["pass_rate"] is None else f"{row['pass_rate']:.0%} of {row['verdicts']}"
    unpriced = " plus unpriced" if row["unpriced"] else ""
    return rate, f"${row['usd'] / row['runs']:.2f}{unpriced} and {row['minutes'] / row['runs']:.1f} min a run"


def render(found: Iterable[dict[str, Any]]) -> str:
    lines: list[str] = []
    last = ""
    for row in found:
        if row["step"] != last:
            last = row["step"]
            lines.append(last)
        runs = row["runs"]
        said = [f"{runs} runs"]
        if runs:  # a model that never started has no figures to average
            rate, spend = figures(row)
            said += [f"pass rate {rate}", f"{row['stops']} stops for you", f"{row['rounds']} rounds", spend]
        if row["failed_starts"]:
            said.append(f"{row['failed_starts']} failed starts")
        if runs or any(row[name] for name in LATER):
            said.append(f"later bugs: {row['second_check_bugs']} from the second check of {row['second_checks']} PRs, {row['ci_failures']} CI failures, {row['follow_up_fixes']} follow-up fixes")
        lines.append(f"  {row['arm']} {row['model'] or 'default'}: {', '.join(said)}")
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
        elif e["type"] == "trial_left":
            first.pop((*run, attempt[run], e["step"]), None)
    runs = Counter(step for (*_, step), n in first.items() if n > read)
    return {step: runs[step] for step, limit in limits.items() if runs[step] > limit}
