"""Which version of the pipeline and prompts each run started with, and the figures of each for `stats --by-version`. See versions.md."""

import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any, TypeVar

from .. import app_evidence
from ..engine_base import closing
from ..pipeline import MARK, contract_text, prompt_text, prompts_of, shipped, workflow_files
from ..shadow import claims
from ..stats import shadow_verdicts
from . import gate_pick, odd_cases, trial

K = TypeVar("K")
CELL = "settings of the cell"  # the part that holds its budget, rounds and the like
SHAPES = ("pipeline", "steps", "drop", "insert", "step", "rounds", "reviewer_models")  # of a cell, which the parts of its pipeline hold
SIDES = ("before", "after")  # of a change
NO_VERSION = "No run has a version yet, so there's nothing to compare."
NO_CHANGE = "Each part is the same in every run so far, so there's nothing to compare."
JUDGED = {"matched": "matched", "false": "false_approvals", "missed": "missed_savings"}  # by the outcome of a shadow verdict


def digest(pipeline: dict[str, Any], cell: str, settings: dict[str, Any], path: Path, repo: str) -> str:
    """A short hash of what a run starts with. It reads what files hold and never where they sit, so two machines agree."""
    return _hash([pipeline, cell, settings, *_files(pipeline, cell, path, repo)], 12)


def parts_of(pipeline: dict[str, Any], cell: str, settings: dict[str, Any], path: Path, repo: str) -> dict[str, str]:
    """A shorter hash of each part of that: a file by its name, the order of the steps, the settings of each step and those of the cell."""
    prompts, added, (contract, reports, *mine) = _files(pipeline, cell, path, repo)
    name = pipeline.get("name", "pipeline")
    order = {key: value for key, value in pipeline.items() if key != "steps"} | {"steps": [step["id"] for step in pipeline["steps"]]}
    files = {**added, **prompts, "contract.md": contract, "reports.md": reports, "workflow.md": mine}
    made = {**files, f"{name} steps": order, **{f"{name}.{step['id']}": step for step in pipeline["steps"]}, CELL: {key: value for key, value in settings.items() if key not in SHAPES}}
    return {part: _hash(held, 6) for part, held in made.items()}


def _hash(held: Any, length: int) -> str:
    return hashlib.sha256(json.dumps(held, sort_keys=True).encode()).hexdigest()[:length]


def _files(pipeline: dict[str, Any], cell: str, path: Path, repo: str) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """The text of the prompts, of the files workshop adds to them and of the files each run reads."""
    rules = lambda name: contract_text(name, repo).partition(MARK)[2] if shipped(name) else ""  # noqa: E731
    prompts = {name: prompt_text(name, path, repo, own=True) + rules(name) for name in prompts_of(pipeline)}
    added = {name: contract_text(name, repo) for name in _added(pipeline, cell, prompts)}
    shared = [contract_text("contract.md", repo), contract_text("reports.md", repo), *(file.read_text(encoding="utf-8").strip() for file in workflow_files(path, repo))]
    return prompts, added, shared


def _added(pipeline: dict[str, Any], cell: str, prompts: dict[str, str]) -> set[str]:
    """The files workshop puts after a prompt, for the steps this pipeline has."""
    agents = [step for step in pipeline["steps"] if step["kind"] == "agent"]
    names = {closing(step) for step in agents} - {""}
    if any("rubric" in step for step in agents):
        names.add("rubric.md")
    if {"tasks", app_evidence.STEP} <= {step["id"] for step in pipeline["steps"]}:
        names.add("visible.md")
    if any(odd_cases.listed(step, cell) for step in agents):
        names.add("odd-cases.md")
    if pipeline.get("name") != "analysis" and any(gate_pick.on_a_plan(step) for step in pipeline["steps"]):
        names.add("built-on.md")
    if pipeline.get("name") != "analysis" and any(step["id"] == "tasks" for step in agents):
        names |= {"plan-clash.md", "weigh-clash.md"}
    if any("{tests}" in text for text in prompts.values()):
        names |= {"finding-test.md", "fix-finding-tests.md", "same-reason.md"}
    return names


@dataclass
class Start:
    """One start of a run that logged a version, with its events in the window."""

    repo: str
    version: str
    cell: str
    parts: dict[str, str]
    events: list[dict[str, Any]]


def _starts(events: list[dict[str, Any]], since: str = "") -> Iterator[Start]:
    for (repo, _), attempts in claims(events).items():
        for attempt in attempts:
            claim = next((e for e in attempt if e["type"] == "claimed" and e.get("version")), None)
            if not claim:
                continue
            skipped: set[str] = set()
            mine = [e for e in attempt if not trial.no_round(e, skipped) and e["type"] in ("claimed", "step", "spent", "shadow") and not e.get("scorer") and e["at"][:10] >= since]
            if mine:
                yield Start(repo, claim["version"], next((e["cell"] for e in attempt if e["type"] == "profiled"), "") or "none", claim.get("parts") or {}, mine)


def _sums(events: list[dict[str, Any]], keyed: Iterable[tuple[K, Start]]) -> dict[K, dict[str, Any]]:
    """The figures of the starts under each key. A start can be under more than one."""
    found: dict[K, dict[str, Any]] = {}
    of: dict[int, list[K]] = defaultdict(list)  # by shadow event, the keys of its start
    for key, start in keyed:
        day = start.events[0]["at"][:10]
        row = found.setdefault(key, {"first_day": day, "runs": 0, "verdicts": 0, "passed": 0, "judged": 0, **dict.fromkeys(JUDGED.values(), 0), "spent": []})
        row["first_day"] = min(row["first_day"], day)
        trial.tally(row, _of_rounds(start.events))
        for e in start.events:
            if e["type"] == "shadow":
                of[id(e)].append(key)
    for _, _, e, outcome in shadow_verdicts(events):
        for key in of.get(id(e), ()) if outcome in JUDGED else ():  # a restacked one was never judged
            found[key]["judged"] += 1
            found[key][JUDGED[outcome]] += 1
    return found


def rows(events: list[dict[str, Any]], since: str = "", named: Callable[[str, str], tuple[str, str]] = lambda version, cell: (version, cell)) -> list[dict[str, Any]]:
    """Sums for each version and cell, over each start that logged a version. `named` renames them, and rows that then match are added up."""
    found = _sums(events, ((named(start.version, start.cell), start) for start in _starts(events, since)))
    ordered = sorted(found.items(), key=lambda item: (item[0][1], item[1]["first_day"], item[0][0]))  # by cell, as rows of one cell compare
    return [trial._row({"version": version, "cell": cell}, sums) for (version, cell), sums in ordered]


def changes(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Each change to one part, the newest first, with the runs on each side of it. A run is on two sides where the part changed before and after it."""
    starts = sorted(_starts(events), key=lambda start: start.events[0]["at"])
    seen: dict[tuple[str, str, str], list[list[Start]]] = defaultdict(list)  # by part and where it is set, the starts between two changes
    for start in starts:
        for part, held in start.parts.items():
            spans = seen[part, start.repo, "" if part.endswith(".md") else start.cell]  # a cell sets its steps, and a repo its files
            if not spans or spans[-1][-1].parts[part] != held:
                spans.append([])
            spans[-1].append(start)
    keyed: list[tuple[tuple[str, str, str, str], Start]] = []
    for (part, *_), spans in seen.items():
        for sides in pairwise(spans):
            was, now = (side[0].parts[part] for side in sides)
            keyed += [((part, was, now, side), start) for side, runs in zip(SIDES, sides, strict=True) for start in runs]
    cells: dict[tuple[str, ...], set[str]] = defaultdict(set)
    for key, start in keyed:
        cells[key[:3]].add(start.cell)
    sums = _sums(events, keyed)
    found = [{"part": part, "was": was, "now": now, "cells": sorted(cells[part, was, now]), **{side: trial._row({}, sums[part, was, now, side]) for side in SIDES}} for part, was, now in cells]
    found.sort(key=lambda one: one["part"])
    return {"changes": sorted(found, key=lambda one: one["after"]["first_day"], reverse=True), "with_parts": sum(bool(start.parts) for start in starts), "no_parts": sum(not start.parts for start in starts)}


def _of_rounds(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`events` without the verdicts that no agent's round gave, such as those of a gate, Copilot or a command."""
    ran: set[str] = set()  # the steps with a round since their last verdict
    found = []
    for e in events:
        if e["type"] == "spent" and not e.get("check"):
            ran.add(e["step"])
        elif e["type"] == "step" and e.get("verdict"):
            if e["step"] not in ran:
                continue
            ran.remove(e["step"])
        found.append(e)
    return found


def render(found: dict[str, Any]) -> str:
    lines = []
    for one in found["changes"]:
        lines.append(f"{one['part']}, changed {one['after']['first_day']} ({', '.join('no cell' if cell == 'none' else cell for cell in one['cells'])})")
        for side in SIDES:
            row = one[side]
            rate, spend = trial.figures(row)
            shadow = f"shadow verdicts: {row['judged']} judged, {row['matched']} matched, {row['false_approvals']} false approvals, {row['missed_savings']} missed savings"
            lines.append(f"  {side}: {row['runs']} runs, pass rate {rate}, {row['rounds']} rounds, {spend}, {shadow}")
    if found["with_parts"] and not lines:
        lines.append(NO_CHANGE)
    if found["no_parts"]:
        lines.append(f"{found['no_parts']} runs not comparable: they logged a version and not its parts.")
    return "\n".join(lines) or NO_VERSION
