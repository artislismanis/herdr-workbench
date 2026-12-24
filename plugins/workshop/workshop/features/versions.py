"""Which version of the pipeline and prompts each run started with, and the figures of each for `stats --by-version`. See versions.md."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import app_evidence
from ..engine_base import closing
from ..pipeline import MARK, contract_text, prompt_text, prompts_of, shipped, workflow_files
from ..shadow import claims
from ..stats import shadow_verdicts
from . import odd_cases, trial

NO_VERSION = "No run has a version yet, so there's nothing to compare."
JUDGED = {"matched": "matched", "false": "false_approvals", "missed": "missed_savings"}  # by the outcome of a shadow verdict


def digest(pipeline: dict[str, Any], cell: str, settings: dict[str, Any], path: Path, repo: str) -> str:
    """A short hash of what a run starts with. It reads what files hold and never where they sit, so two machines agree."""
    rules = lambda name: contract_text(name, repo).partition(MARK)[2] if shipped(name) else ""  # noqa: E731
    prompts = {name: prompt_text(name, path, repo, own=True) + rules(name) for name in prompts_of(pipeline)}
    added = {name: contract_text(name, repo) for name in _added(pipeline, cell, prompts)}
    shared = [contract_text("contract.md", repo), contract_text("reports.md", repo), *(file.read_text(encoding="utf-8").strip() for file in workflow_files(path, repo))]
    made = json.dumps([pipeline, cell, settings, prompts, added, shared], sort_keys=True)
    return hashlib.sha256(made.encode()).hexdigest()[:12]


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
    if pipeline.get("name") != "analysis" and any(step["id"] == "tasks" for step in agents):
        names |= {"plan-clash.md", "weigh-clash.md"}
    if any("{tests}" in text for text in prompts.values()):
        names |= {"finding-test.md", "fix-finding-tests.md"}
    return names


def rows(events: list[dict[str, Any]], since: str = "", named: Callable[[str, str], tuple[str, str]] = lambda version, cell: (version, cell)) -> list[dict[str, Any]]:
    """Sums for each version and cell, over each start that logged a version. `named` renames them, and rows that then match are added up."""
    found: dict[tuple[str, str], dict[str, Any]] = {}
    of: dict[int, tuple[str, str]] = {}  # by shadow event, the row of its start
    for attempts in claims(events).values():
        for attempt in attempts:
            if not (version := next((e.get("version") for e in attempt if e["type"] == "claimed"), None)):
                continue
            key = named(version, next((e["cell"] for e in attempt if e["type"] == "profiled"), "") or "none")
            skipped: set[str] = set()
            mine = [e for e in attempt if not trial.no_round(e, skipped) and e["type"] in ("claimed", "step", "spent", "shadow") and not e.get("scorer") and e["at"][:10] >= since]
            if not mine:
                continue
            day = mine[0]["at"][:10]
            row = found.setdefault(key, {"first_day": day, "runs": 0, "verdicts": 0, "passed": 0, "judged": 0, **dict.fromkeys(JUDGED.values(), 0), "spent": []})
            row["first_day"] = min(row["first_day"], day)
            trial.tally(row, _of_rounds(mine))
            of.update({id(e): key for e in mine if e["type"] == "shadow"})
    for _, _, e, outcome in shadow_verdicts(events):
        if (key := of.get(id(e))) and outcome in JUDGED:  # a restacked one was never judged
            found[key]["judged"] += 1
            found[key][JUDGED[outcome]] += 1
    ordered = sorted(found.items(), key=lambda item: (item[0][1], item[1]["first_day"], item[0][0]))  # by cell, as rows of one cell compare
    return [trial._row({"version": version, "cell": cell}, sums) for (version, cell), sums in ordered]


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


def render(found: list[dict[str, Any]]) -> str:
    lines = []
    for row in found:
        rate, spend = trial.figures(row)
        cell = "no cell" if row["cell"] == "none" else row["cell"]
        shadow = f"shadow verdicts: {row['judged']} judged, {row['matched']} matched, {row['false_approvals']} false approvals, {row['missed_savings']} missed savings"
        lines.append(f"{row['version']} ({cell}, first seen {row['first_day']}): {row['runs']} runs, pass rate {rate}, {row['rounds']} rounds, {spend}, {shadow}")
    return "\n".join(lines) or NO_VERSION
