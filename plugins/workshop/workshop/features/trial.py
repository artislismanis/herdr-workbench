"""A step's trial of a second model, effort or prompt: the draw, the figures by arm and when a result is overdue a read. See trial.md."""

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any, TypeVar

from .. import scoring
from ..events import ID, NAME, REASON, Event, Field
from ..pipeline import EFFORT
from ..reason_codes import wait_in_trial
from ..shadow import claims
from ..stats import _totals
from ..store import Run

Arm = tuple[str, str, str, str]  # the step, `main` or `trial`, and the model and effort it started on
PR = tuple[str, str]  # its repo and URL
T = TypeVar("T")

RUNS = 50  # runs of a step since the last read before the doctor warns, for a trial that sets no `runs`
EVENTS = {"trial_read": Event("2026-12-22", "`workshop stats --by-arm` printed the result of the trials, which is logged under `workshop` and `trial`."),
          "trial_start_failed": Event("2026-12-22", "A trial start failed, so the run took the main arm for that step.", {"step": Field("the step on trial", mark=ID), "model": Field("the trial model", mark=NAME, sent_as="arm_model"), "reason": REASON}, {"effort": Field("the effort of the trial arm, empty where the trial names none", "2026-12-25", mark=NAME, sent_as="arm_effort")}),
          "trial_left": Event("2026-12-23", "A run left the trial of a step for good, so it counts for neither arm.", {"step": Field("the step on trial", mark=ID), "reason": REASON})}
PASSED = ("PASS", "READY", "DONE", "FIXED", "REPLIED", "REWORK", "TALK", "TALK_LARGE", "RERUN")  # the round did its job
UNGRADED = ("APPROVE", "COMMENT", "REQUEST_CHANGES", "SKIPPED", "", None)  # no pass or fail of the round, as a review verdict judges the PR
STOPPING = ("BLOCKED", "CHANGES_NEEDED", "FAILED", "NOT_SHOWN", "COULD_NOT_RUN", "NEEDS_YOU", "RERUN", "REJECTED")  # a `done` the run can stop after
LATER = ("second_checks", "second_check_bugs", "ci_failures", "follow_up_fixes")  # the bugs found after the review, and the PRs checked
DECIDES, GUARDS = "cost", ("later_bugs", "ci_failures")  # how to judge a trial that doesn't say
NO_ARM = "No run has an arm yet. Set `trial` on a step: see docs/reference/pipelines.md."


def draws(run: Run, step: dict[str, Any]) -> bool:
    """Whether the next start of this step draws its arm."""
    trial, name = step.get("trial"), step["id"]
    return bool(trial) and name not in run.arms and name not in run.off_trial and not run.cell.endswith("-high") and (not trial.get("later") or name in run.kept())


def main_arm(step: dict[str, Any]) -> dict[str, Any]:
    """What the main arm runs on. It has an effort only where the trial names one, and only such an arm climbs."""
    return {"arm": "main", "model": step.get("model", "")} | ({"effort": step.get("effort", EFFORT)} if "effort" in step["trial"] else {})


def draw(step: dict[str, Any]) -> dict[str, Any]:
    """The arm a step of a run keeps, as its step events carry it."""
    trial = step["trial"]
    decides = trial.get("decides", DECIDES)
    drawn = main_arm(step) | {"share": trial["share"], "trial": trial_id(trial), "decides": decides, "guards": [name for name in trial.get("guards", GUARDS) if name != decides]}
    if trial.get("later"):
        drawn["later"] = True
    if scoring.RNG.random() * 100 < trial["share"]:
        drawn |= {"arm": "trial"} | {key: trial[key] for key in ("model", "effort") if key in trial}
    return drawn


def trial_id(trial: dict[str, Any]) -> str:
    """A short hash of what makes two trials differ. A new share, limit or line on how to judge it leaves the trial the same."""
    made = json.dumps({key: trial[key] for key in ("model", "effort", "prompt", "again", "later") if trial.get(key)}, sort_keys=True)
    return hashlib.sha256(made.encode()).hexdigest()[:6]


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


@dataclass
class Attempt:
    """One start of a run, with what each step on trial did in it."""

    events: list[dict[str, Any]]
    last: bool  # no later start of the same run
    drawn: tuple[Arm, ...] = ()  # the arm each step ended on
    taken: dict[Arm, list[dict[str, Any]]] = field(default_factory=dict)  # the events of each arm the run was on
    failed: list[Arm] = field(default_factory=list)  # the trial arms that failed to start
    ci_failures: int = 0


def _arm(e: dict[str, Any]) -> Arm:
    return e["step"], e["arm"], e["model"], e.get("effort", "")


def attempts(events: list[dict[str, Any]], since: str = "") -> Iterator[Attempt]:
    for starts in claims(events).values():
        for number, attempt in enumerate(starts, 1):
            left = {e["step"] for e in attempt if e["type"] == "trial_left"}  # whenever it left, so `since` doesn't matter
            arms: dict[str, Arm] = {}  # the arm in force for each step, from its first one on
            before: set[str] = set()  # the steps with a round before their draw, which counts for neither arm
            for e in attempt:
                if e["type"] == "step" and e["step"] not in left | before:
                    if "arm" in e:
                        arms.setdefault(e["step"], _arm(e))
                    elif e["state"] == "running" and e["step"] not in arms:
                        before.add(e["step"])
            one = Attempt(attempt, number == len(starts))
            skipped: set[str] = set()
            at = ""  # the step the run is at, for a stop that names none
            for e in attempt:
                if e["type"] == "step":
                    at = e["step"] if e["state"] == "running" or e.get("verdict") in STOPPING else ""
                    if "arm" in e and e["step"] not in left:
                        arms[e["step"]] = _arm(e)
                elif e["type"] in ("sent_to", "overridden"):
                    at = ""
                elif e["type"] == "trial_start_failed" and e["step"] not in left and e["at"][:10] >= since:
                    one.failed.append(_arm(e | {"arm": "trial"}))
                step = at if e.get("held_as") in ("stop", "wait") and "step" not in e else e.get("step", "")
                if step in arms and not no_round(e, skipped) and e.get("held_as", e["type"]) in ("step", "spent", "stop", "wait") and e["at"][:10] >= since:
                    one.taken.setdefault(arms[step], []).append(e)
            one.drawn = tuple(arms.values())
            one.ci_failures = sum(e["type"] == "step" and e["step"] == "ci" and e.get("verdict") == "FAILED" and e["at"][:10] >= since for e in attempt)
            yield one


def stops(events: list[dict[str, Any]]) -> int:
    return sum(e.get("held_as") == "stop" or e.get("held_as") == "wait" and wait_in_trial(e["reason"], e.get("reason_code")) for e in events)


def after_review(events: list[dict[str, Any]], builds: dict[int, T], since: str = "") -> tuple[dict[tuple[PR, T], set[tuple[str, str]]], set[tuple[PR, T, str]]]:
    """What a second check found blocking in each PR it read, and the follow-up fixes of each. `builds` says whose PR it is, by the event that opened or rebuilt it."""
    built: dict[PR, T] = {}  # by PR, the run that had last built it by now
    numbered: dict[tuple[str, str], PR] = {}
    checked: defaultdict[tuple[PR, T], set[tuple[str, str]]] = defaultdict(set)
    fixes: set[tuple[PR, T, str]] = set()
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
    return checked, fixes


def opened(attempt: Attempt) -> list[int]:
    """The events that opened or rebuilt the PR of a run."""
    return [id(e) for e in attempt.events if e["type"] == "step" and e.get("pr")]


def rows(events: list[dict[str, Any]], since: str = "", named: Callable[[str, str], tuple[str, str]] = lambda step, model: (step, model)) -> list[dict[str, Any]]:
    """Sums for each step, arm, model and effort, over the runs that drew an arm. `named` renames a step and model, and rows that then match are added up."""
    found: dict[Arm, dict[str, Any]] = {}

    def row(step: str, arm: str, model: str, effort: str) -> dict[str, Any]:
        label, model = named(step, model)
        return found.setdefault((label, arm, model, effort), {"runs": 0, "verdicts": 0, "passed": 0, "stops": 0, "failed_starts": 0, **dict.fromkeys(LATER, 0), "spent": []})

    builds: dict[int, tuple[Arm, ...]] = {}
    for one in attempts(events, since):
        builds.update(dict.fromkeys(opened(one), one.drawn))
        for key in one.failed:
            row(*key)["failed_starts"] += 1
        for key in one.drawn if one.ci_failures else ():
            row(*key)["ci_failures"] += one.ci_failures
        for key, some in one.taken.items():
            sums = row(*key)
            tally(sums, some)
            sums["stops"] += stops(some)
    checked, fixes = after_review(events, builds, since)
    for (_, drawn), bugs in checked.items():
        for key in drawn:
            row(*key)["second_checks"] += 1
            row(*key)["second_check_bugs"] += len(bugs)
    for _, drawn, _ in fixes:
        for key in drawn:
            row(*key)["follow_up_fixes"] += 1
    return [_row({"step": step, "arm": arm, "model": model, "effort": effort}, sums) for (step, arm, model, effort), sums in sorted(found.items())]


def _row(names: dict[str, str], row: dict[str, Any]) -> dict[str, Any]:
    total = _totals(row.pop("spent"))
    rate = round(row["passed"] / row["verdicts"], 4) if row["verdicts"] else None
    return {**names, **row, "pass_rate": rate, "rounds": total["rounds"], "usd": round(total["usd"], 4), "minutes": round(total["minutes"], 1), "unpriced": total["unpriced"]}


def figures(row: dict[str, Any]) -> tuple[str, str]:
    """A row's pass rate, then its cost and time, as its line of text says them."""
    rate = "none" if row["pass_rate"] is None else f"{row['pass_rate']:.0%} of {row['verdicts']}"
    unpriced = " plus unpriced" if row["unpriced"] else ""
    return rate, f"${row['usd'] / row['runs']:.2f}{unpriced} and {row['minutes'] / row['runs']:.1f} min a run"


def on(model: str, effort: str) -> str:
    return f"{model or 'default'} at {effort}" if effort else model or "default"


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
        lines.append(f"  {row['arm']} {on(row['model'], row['effort'])}: {', '.join(said)}")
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
