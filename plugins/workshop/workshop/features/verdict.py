"""What the runs of a trial say so far: the gap in each figure, its likely range and one verdict. See trial.md."""

from collections import defaultdict
from dataclasses import dataclass, field
from math import ceil, sqrt
from statistics import NormalDist, fmean, variance
from typing import Any

from ..events import ID, NAME, NUMBER, Event, Field, ended_as
from ..stats import _totals
from . import trial

LEAST = 10  # values of a figure each arm needs before a verdict
SMALL = 0.2  # a gap below this share of the main arm is too small to act on
SURE = NormalDist().inv_cdf(0.975)  # for a 95% range
KEEP, DROP, SAME, EARLY = "keep the trial", "keep main", "no difference", "too early"
ARMS = ("main", "trial")
PAIRED = ("cost", "minutes", "rounds", "later_bugs", "ci_failures")  # the figures the event has for both arms
SAID = {"cost": "cost of the run", "minutes": "minutes of the run", "rounds": "rounds of the step", "stops": "stops for you", "later_bugs": "later bugs a checked PR", "ci_failures": "CI failures a PR"}
EVENTS = {
    "trial_verdict": Event(
        "2026-12-25",
        "`workshop stats --by-arm` or the first tick of a UTC day gave a trial its verdict, which is logged under `workshop` and `trial`.",
        {
            "step": Field("the step on trial", mark=ID),
            "trial": Field("a short hash of the settings of the trial, empty for one from before the hash", mark=ID),
            "verdict": Field(f"`{KEEP}`, `{DROP}`, `{SAME}` or `{EARLY}`", mark=NAME),
            "decides": Field("the figure that decides it", mark=NAME),
            "gap": Field("the mean of that figure on the trial arm, less the mean on the main arm, null with an empty arm", mark=NUMBER),
            "low": Field("the low end of the likely range of the gap, null with under two values in an arm", mark=NUMBER),
            "high": Field("the high end of that range", mark=NUMBER),
            "main_runs": Field("the ended runs in the main arm", mark=NUMBER),
            "trial_runs": Field("the ended runs in the trial arm", mark=NUMBER),
            "runs_to_come": Field("with `too early`, about how many more runs it needs, and 0 with any other verdict", mark=NUMBER),
        },
        {
            "trial_name": Field("the step and the hash, to pick the trial from a list", "2026-12-25", mark=ID),
            "rank": Field("1 for the trial with the newest run, 2 for the next and so on", "2026-12-25", mark=NUMBER),
            **{f"{arm}_{name}": Field(f"the mean {SAID[name]} on the {arm} arm, null with no value", "2026-12-25", mark=NUMBER) for name in PAIRED for arm in ARMS},
        },
    )
}


@dataclass
class Trial:
    """The ended runs of one trial, by arm, and the settings line its newest run logged."""

    step: str
    id: str
    line: dict[str, Any] = field(default_factory=dict)
    arms: dict[str, dict[str, None]] = field(default_factory=lambda: {arm: {} for arm in ARMS})  # what each arm started on, as a set in order
    runs: dict[str, int] = field(default_factory=lambda: dict.fromkeys(ARMS, 0))
    values: dict[str, dict[str, list[float]]] = field(default_factory=lambda: {arm: defaultdict(list) for arm in ARMS})
    moved: int = 0  # runs with rounds in both arms
    rank: int = 0  # 1 has the newest run


def trials(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each trial with its figures and verdict, by step and then the oldest first."""
    starts = list(trial.attempts(events))
    checked, _ = trial.after_review(events, {id_: number for number, one in enumerate(starts) for id_ in trial.opened(one)})
    bugs: dict[int, list[float]] = defaultdict(list)
    for (_, number), found in checked.items():
        bugs[number].append(len(found))
    joins = _joins(events)
    held: dict[tuple[str, str], Trial] = {}
    newest: dict[tuple[str, str], int] = {}
    order = {id(e): n for n, e in enumerate(events)}
    for number, one in enumerate(starts):
        for step, *_ in one.drawn:
            lines = [e for e in one.events if e["type"] == "step" and e["step"] == step and "arm" in e]
            name = lines[-1].get("trial") or joins.get(step, "")
            mine = held.setdefault((step, name), Trial(step, name))
            if order[id(lines[0])] >= newest.get((step, name), 0):
                newest[step, name], mine.line = order[id(lines[0])], lines[-1]
            if not one.last or not any(e["type"] == "finished" or ended_as(e) for e in one.events):
                continue  # a run still going looks cheap
            if len({e["arm"] for e in lines}) > 1:
                mine.moved += 1
                continue
            _add(mine, one, lines[-1], bugs[number])
    for rank, name in enumerate(sorted(newest, key=lambda name: newest[name], reverse=True), 1):
        held[name].rank = rank
    return [_judged(one) for one in sorted(held.values(), key=lambda one: one.step)]


def _joins(events: list[dict[str, Any]]) -> dict[str, str]:
    """By step, the trial that runs from before the hash count in: the first with no `effort` and no `later`, once both ran the same model on the trial arm."""
    first: dict[str, str] = {}
    models: dict[tuple[str, str], set[str]] = defaultdict(set)  # those of the trial arm
    for e in events:
        if e["type"] == "step" and "arm" in e:
            name = e.get("trial", "")
            if name and not {"effort", "later"} & e.keys():
                first.setdefault(e["step"], name)
            if e["arm"] == "trial":
                models[e["step"], name].add(e["model"])
    return {step: name for step, name in first.items() if not (old := models[step, ""]) or old & models[step, name]}


def _add(mine: Trial, one: trial.Attempt, line: dict[str, Any], bugs: list[float]) -> None:
    arm, values = line["arm"], mine.values[line["arm"]]
    mine.runs[arm] += 1
    mine.arms[arm][trial.on(line["model"], line.get("effort", ""))] = None
    spent = [e for e in one.events if e["type"] == "spent" and not e.get("scorer")]
    whole, taken = _totals(spent), [e for key, some in one.taken.items() if key[0] == mine.step for e in some]
    if spent and not whole["unpriced"]:
        values["cost"].append(round(whole["usd"], 4))
    values["minutes"].append(round(whole["minutes"], 4))
    values["rounds"].append(_totals([e for e in taken if e["type"] == "spent"])["rounds"])
    values["stops"].append(trial.stops(taken))
    if trial.opened(one):
        values["ci_failures"].append(one.ci_failures)
    values["later_bugs"] += bugs


def _gap(main: list[float], other: list[float]) -> dict[str, Any]:
    """The mean of each arm, the gap and a normal 95% range for it, rounded first so equal arms differ by nothing."""
    found: dict[str, Any] = {"main": round(fmean(main), 4) if main else None, "main_n": len(main), "trial": round(fmean(other), 4) if other else None, "trial_n": len(other), "gap": None, "low": None, "high": None}
    if main and other:
        gap = fmean(other) - fmean(main)
        found["gap"] = round(gap, 4)
        if min(len(main), len(other)) > 1:
            half = SURE * sqrt(variance(main) / len(main) + variance(other) / len(other))
            found |= {"low": round(gap - half, 4), "high": round(gap + half, 4)}
    return found


def _judged(one: Trial) -> dict[str, Any]:
    decides = one.line.get("decides", trial.DECIDES)
    guards = list(one.line.get("guards", trial.GUARDS))
    figures = {name: _gap(one.values["main"][name], one.values["trial"][name]) for name in dict.fromkeys([decides, *guards, *trial.GUARDS, *PAIRED])}
    no_value = [name for name in guards if any(one.runs.values()) and not any(one.values[arm][name] for arm in ARMS)]
    verdict, more = _verdict(one, figures, decides, guards)
    return {
        "step": one.step, "trial": one.id, "trial_name": f"{one.step} {one.id}" if one.id else f"{one.step}, no hash", "rank": one.rank, "verdict": verdict, "decides": decides, **{key: figures[decides][key] for key in ("gap", "low", "high")},
        "main_runs": one.runs["main"], "trial_runs": one.runs["trial"], "runs_to_come": more,
        "guards": guards, "no_value": no_value, "arms": {arm: list(one.arms[arm]) for arm in ARMS}, "figures": figures,
        "no_price": sum(one.runs[arm] - len(one.values[arm]["cost"]) for arm in ARMS), "moved": one.moved,
    }


def _verdict(one: Trial, figures: dict[str, dict[str, Any]], decides: str, guards: list[str]) -> tuple[str, int]:
    """The first rule that fits, as trial.md lists them, and the runs still to come where it is too early."""
    judged = [decides, *guards]
    if short := max(_missing(one, name, arm) for name in judged for arm in ARMS):
        return EARLY, short
    found = figures[decides]
    if any(figures[name]["low"] > 0 for name in judged):
        return DROP, 0
    worse = [name for name in guards if figures[name]["gap"] > SMALL * figures[name]["main"]]
    better = found["high"] < 0
    if better and not worse:
        return KEEP, 0
    if max(abs(found["low"]), abs(found["high"])) <= SMALL * found["main"]:
        return SAME, 0
    runs = sum(one.runs.values())
    return EARLY, max(_to_settle(figures[name], runs) for name in (worse if better else [decides]))


def _missing(one: Trial, name: str, arm: str) -> int:
    """About how many more runs it takes to give this arm enough values of a figure, at the share of the trial and the rate so far."""
    have, share = len(one.values[arm][name]), one.line.get("share", 50) / 100
    if have >= LEAST:
        return 0
    rate = have / one.runs[arm] if have else 1  # a figure no run has yet says nothing of its rate
    return ceil((LEAST - have) / min(rate, 1) / (share if arm == "trial" else 1 - share))


def _to_settle(figure: dict[str, Any], runs: int) -> int:
    """About how many more runs narrow the range until it clears 0 or fits inside the small gap, were the gap to stay as it is."""
    gap, half = abs(figure["gap"]), (figure["high"] - figure["low"]) / 2
    target = max(gap, SMALL * figure["main"] - gap) or half
    return max(1, ceil(runs * ((half / target) ** 2 - 1)))


def logged(found: dict[str, Any]) -> dict[str, Any]:
    """The fields of a trial that its event takes."""
    flat = found | {f"{arm}_{name}": found["figures"][name][arm] for name in PAIRED for arm in ARMS}
    event = EVENTS["trial_verdict"]
    return {name: flat[name] for name in (*event.required, *event.optional)}


def _said(name: str, value: float | None, sign: str = "") -> str:
    money = "$" if name == "cost" else ""
    return "none" if value is None else f"{'-' if value < 0 else sign}{money}{abs(value):.2f}"


def render(found: list[dict[str, Any]]) -> str:
    lines = []
    for one in found:
        lines += ["", f"Trial on {one['step']}{', ' + one['trial'] if one['trial'] else ''}: main on {_arms(one, 'main')}, trial on {_arms(one, 'trial')}"]
        table = [("", f"main ({one['main_runs']} runs)", f"trial ({one['trial_runs']} runs)", "gap", "likely range")]
        for name, n in one["figures"].items():
            role = " (decides)" if name == one["decides"] else " (guard)" if name in one["guards"] else ""
            likely = "none" if n["low"] is None else f"{_said(name, n['low'], '+')} to {_said(name, n['high'], '+')}"
            table.append((SAID[name] + role, *(f"{_said(name, n[arm])} from {n[f'{arm}_n']}" for arm in ARMS), _said(name, n["gap"], "+"), likely))
        widths = [max(map(len, column)) for column in zip(*table, strict=True)]
        lines += ["  " + "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip() for row in table]
        if one["no_price"]:
            lines.append(f"  {one['no_price']} runs left out of the cost, as a round has no price")
        if one["moved"]:
            lines.append(f"  {one['moved']} runs left out, as each had rounds in both arms")
        lines += [f"  No ended run has a value for {SAID[name]}. If none ever will, leave `{name}` out of `guards`" for name in one["no_value"]]
        lines.append(f"  Verdict: {one['verdict']}" + (f", about {one['runs_to_come']} more runs to come" if one["runs_to_come"] else ""))
    return "\n".join(lines)


def _arms(one: dict[str, Any], arm: str) -> str:
    return " or ".join(one["arms"][arm]) or "no ended run"
