"""The delivery profile table: what a ticket's size and risk choose, as data in profiles.toml, which a repo can replace a cell of."""

import re
import tomllib
from pathlib import Path
from typing import Any

from .pipeline import RISKS, SHIPPED, SIZES, PipelineError, blocks, expand, raw, validate

CELLS = tuple(f"{size}-{risk}" for size in SIZES for risk in RISKS)
FILE = SHIPPED.parent / "profiles.toml"
CELL_KEYS = {"prepare", "pipeline", "steps", "drop", "insert", "step", "rounds", "max_usd"}
UNSIZED = "M"  # a ticket with no size, which gets today's pipeline
RISK = "low"  # a ticket never rated


def shipped() -> dict[str, dict[str, Any]]:
    return tomllib.loads(FILE.read_text(encoding="utf-8"))


def overrides(repo: dict[str, Any]) -> dict[str, Any]:
    found = repo.get("profiles", {})
    if not isinstance(found, dict):
        raise PipelineError("profiles is a table with a table for each cell, like [repos.<name>.profiles.S-low]")
    if unknown := sorted(set(found) - set(CELLS)):
        raise PipelineError(f"profiles.{unknown[0]} isn't a cell: they are {', '.join(CELLS)}")
    return found


def cell_for(size: str, risk: str = RISK) -> str:
    return f"{size if size in SIZES else UNSIZED}-{risk}"


def check(name: str, cell: Any) -> None:
    """What's wrong with a cell's own settings, raised as a pipeline error. What its steps get wrong is found when it's built."""
    where = f"profiles.{name}"
    if not isinstance(cell, dict) or set(cell) - CELL_KEYS:
        raise PipelineError(f"{where}: a cell takes only {sorted(CELL_KEYS)}")
    for key in ("prepare", "pipeline"):
        if key in cell and not (isinstance(cell[key], str) and re.fullmatch(r"[a-z][a-z0-9-]*", cell[key])):
            raise PipelineError(f"{where}: {key} is a pipeline name")
    if "rounds" in cell and (isinstance(cell["rounds"], bool) or not isinstance(cell["rounds"], int) or cell["rounds"] < 1):
        raise PipelineError(f"{where}: rounds is a whole number, 1 or more")
    if "max_usd" in cell and (isinstance(cell["max_usd"], bool) or not isinstance(cell["max_usd"], (int, float)) or not cell["max_usd"] >= 0):
        raise PipelineError(f"{where}: max_usd is a number, 0 or more")
    if "drop" in cell and not (isinstance(cell["drop"], list) and all(isinstance(i, str) for i in cell["drop"])):
        raise PipelineError(f"{where}: drop is a list of step ids")
    if "insert" in cell and not (isinstance(cell["insert"], dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in cell["insert"].items())):
        raise PipelineError(f"{where}: insert is a table of step = \"the step it goes after\"")
    if "steps" in cell and ("drop" in cell or "insert" in cell):
        raise PipelineError(f"{where}: steps replaces the list, so drop and insert can't go with it")
    if "step" in cell and not (isinstance(cell["step"], dict) and all(isinstance(t, dict) for t in cell["step"].values())):
        raise PipelineError(f"{where}: step is a table of step settings, a table for each step")


def where_of(name: str) -> str:
    return f"profiles.{name}"


def build(name: str, cell: dict[str, Any], path: Path | None = None, repo: str = "") -> dict[str, Any]:
    """The cell's pipeline: the one it starts from, with its steps and settings, and its round cap on every way back to implement."""
    check(name, cell)
    if cell.get("prepare", "none") != "none":
        raw(cell["prepare"], path, repo)  # a name no pipeline has fails here
    base = raw(cell.get("pipeline", "ticket"), path, repo)
    steps = list(cell["steps"]) if "steps" in cell else [i for i in base["steps"] if not isinstance(i, str) or i not in cell.get("drop", [])]
    for new, after in cell.get("insert", {}).items():
        if new in steps:  # the pipeline has it already, where it wants it
            continue
        if after not in steps:
            raise PipelineError(f"{where_of(name)}: insert {new} after {after}, which isn't a step of the pipeline, so replace the cell with [repos.{repo or '<name>'}.profiles.{name}]")
        steps.insert(steps.index(after) + 1, new)
    lend = (*cell.get("insert", {}), *(i for i in cell.get("steps", []) if i not in base["steps"]))  # what the cell itself adds
    tables = base.get("step", {})
    # A repo's own pipeline may lack one of workshop's steps, and then the cell's settings for it have nothing to change.
    mine = {id: table for id, table in cell.get("step", {}).items() if id in steps or id not in blocks()}
    merged = {id: tables.get(id, {}) | mine.get(id, {}) for id in tables.keys() | mine.keys() if id not in cell.get("drop", [])}
    expanded = expand({k: v for k, v in base.items() if k != "step"} | {"steps": steps} | ({"step": merged} if merged else {}), cell.get("pipeline", "ticket"), lend)
    for step in expanded["steps"]:
        if step["kind"] != "agent":  # a repo's command step named security has no reviewer to hold to a rubric
            step.pop("rubric", None)
    pipeline = validate(expanded)
    if "rounds" in cell:
        for step in pipeline["steps"]:
            for rule in step.get("then", {}).values():
                if rule.get("goto") == "implement" and step["kind"] != "copilot":
                    rule["max"] = cell["rounds"]
    return pipeline


def table(repo: dict[str, Any], path: Path | None = None, repo_name: str = "") -> dict[str, tuple[dict[str, Any], dict[str, Any], bool]]:
    """Each cell with its settings, its pipeline and whether the repo replaced it. A bad cell raises."""
    mine = overrides(repo)
    cells = {name: mine.get(name, cell) for name, cell in shipped().items()}
    return {name: (cell, build(name, cell, path, repo_name), name in mine) for name, cell in cells.items()}


def cell_of(repo: dict[str, Any], size: str, risk: str = RISK) -> tuple[str, dict[str, Any], bool]:
    """The cell a ticket of this size and risk gets: its name, settings and whether the repo replaced it."""
    name = cell_for(size, risk)
    mine = overrides(repo)
    return name, mine.get(name, shipped()[name]), name in mine


def choose(repo: dict[str, Any], size: str, risk: str = RISK, path: Path | None = None, repo_name: str = "") -> tuple[str, dict[str, Any], dict[str, Any], bool]:
    """The ticket's cell, built alone, so one bad cell only stops the tickets that reach it: its name, settings, pipeline and whether the repo replaced it."""
    name, cell, replaced = cell_of(repo, size, risk)
    try:
        built = build(name, cell, path, repo_name)
    except PipelineError as bad:
        if str(bad).startswith(f"{where_of(name)}:"):
            raise
        raise PipelineError(f"{where_of(name)}: {bad}") from bad  # a step's settings are named by their pipeline alone
    return name, cell, built, replaced


def preparing(repo: dict[str, Any], size: str, risk: str) -> str:
    """The pipeline that prepares a new ticket, or none. It's what the cell's prepare names, with the repo's medium_pipeline or prepare_pipeline standing in for workshop's two. A replaced cell that doesn't set prepare takes the shipped cell's own. A repo with its own pipeline skips the table, so size alone decides."""
    name = shipped()[cell_for(size)]["prepare"]
    if "pipeline" not in repo:
        cell_name, cell, _ = cell_of(repo, size, risk)
        check(cell_name, cell)
        name = cell.get("prepare", shipped()[cell_name]["prepare"])
    stand_in = {"prepare-medium": "medium_pipeline", "prepare": "prepare_pipeline"}.get(name)
    return repo.get(stand_in, name) if stand_in else name
