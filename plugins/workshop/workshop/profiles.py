"""The delivery profile table: what a work item's size, risk and floor choose, as data in profiles.toml, which a repo can replace a cell of."""

import re
import tomllib
from pathlib import Path
from typing import Any

from .pipeline import EFFORTS, OLD_STEPS, RENAMED, RISKS, SHIPPED, SIZES, PipelineError, blocks, expand, pipeline_source, raw, renamed, validate

CELLS = tuple(f"{size}-{risk}" for size in SIZES for risk in RISKS)
FILE = SHIPPED.parent / "profiles.toml"
ANALYSIS = SHIPPED.parent / "profiles-analysis.toml"  # by size alone, as a report changes no code
REPO_KEYS = {"medium": "medium_pipeline", "large": "prepare_pipeline"}  # the repo's key that replaces each
CELL_KEYS = {"prepare", "pipeline", "steps", "drop", "insert", "step", "rounds", "max_usd", "second_ai_review", "ladder", "reviewers", "reviewer_models"}
UNSIZED = "M"  # a work item with no size, which gets today's pipeline
RISK = "low"  # a work item never rated
MODELS = ("haiku", "sonnet", "opus", "fable")  # from the smallest to the largest
MODEL = re.compile(rf"(?:claude-)?({'|'.join(MODELS)})(?:-[\d-]+)?(?:\[1m\])?")
FLOOR = "profile-floor:"  # a line of a work item's description
FENCE = re.compile(r"`{3,}|~{3,}|\{(code|noformat)\b[^}]*\}")  # opens or closes a code block, in Markdown or Jira's markup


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


def raise_to(cell: str, floor: str) -> str:
    """The cell, raised on each axis to the floor's where the floor's is higher. No floor leaves it."""
    if not floor:
        return cell
    (size, risk), (least_size, least_risk) = cell.split("-"), floor.split("-")
    return f"{max(size, least_size, key=SIZES.index)}-{max(risk, least_risk, key=RISKS.index)}"


def floor_in(text: str) -> str:
    """The lowest cell a work item's description asks for, or "" with no floor line. Only a whole line counts, alone or wrapped as code, so a mention in a sentence sets none, and nor does an example in a code block. A line that names no cell raises."""
    floor, fence = "", ""
    for written in text.splitlines():
        line = written.strip()
        if fence:
            # Markdown's closes on a line of its own character, at least as long as the opener; Jira's can close mid-line.
            if len(line) >= len(fence) and set(line) == {fence[0]} if fence[0] in "`~" else fence in line:
                fence = ""
            continue
        if opened := FENCE.match(line):
            mark = f"{{{opened[1]}}}" if opened[1] else opened[0]
            if mark not in line[opened.end() :]:  # not closed on the line that opens it
                fence = mark
            continue
        for before, after in (("`", "`"), ("{{", "}}")):
            if line.startswith(before) and line.endswith(after):
                inner = line.removeprefix(before).removesuffix(after)
                if before not in inner and after not in inner:  # one wrapper round the whole line, not two spans
                    line = inner.strip()
        if not line.lower().startswith(FLOOR):
            continue
        if (asked := line[len(FLOOR) :].strip()) not in CELLS:
            raise PipelineError(f"the line {written.strip()!r} names no cell: they are {', '.join(CELLS)}")
        floor = raise_to(floor or asked, asked)
    return floor


def model_rank(model: str) -> int | None:
    """Where a model's alias or full id sits in MODELS, or None for a name that says no family."""
    found = MODEL.fullmatch(model)
    return MODELS.index(found[1]) if found else None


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
    if "second_ai_review" in cell and not isinstance(cell["second_ai_review"], bool):
        raise PipelineError(f"{where}: second_ai_review is true or false")
    if "ladder" in cell:
        ladder = cell["ladder"]
        shape = f"{where}: ladder is a list such as [\"medium\", \"high\", \"opus\"]: efforts from {', '.join(EFFORTS)}, then models from {', '.join(MODELS)}"
        if not (isinstance(ladder, list) and ladder and all(isinstance(word, str) and (word in EFFORTS or model_rank(word) is not None) for word in ladder)):
            raise PipelineError(shape)
        places = [(0, EFFORTS.index(word)) if word in EFFORTS else (1, model_rank(word)) for word in ladder]
        if any(higher <= lower for lower, higher in zip(places, places[1:])):
            raise PipelineError(f"{shape}. Each entry is higher than the one before it")
    count, models = cell.get("reviewers", 1), cell.get("reviewer_models", [])
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 3:
        raise PipelineError(f"{where}: reviewers is a whole number from 1 to 3")
    if not (isinstance(models, list) and len(models) == count - 1 and all(isinstance(m, str) and m for m in models)):
        raise PipelineError(f"{where}: reviewer_models names a model for each reviewer after the first, so {count - 1} here")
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
    """The cell's pipeline: the one it starts from, with its steps and settings, and its round cap on every way back to build."""
    check(name, cell)
    if cell.get("prepare", "none") != "none":
        try:
            raw(cell["prepare"], path, repo)  # a name no pipeline has fails here
        except PipelineError as bad:
            raise PipelineError(f"{where_of(name)}: {bad}") from bad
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
    mine = {id: table for id, table in cell.get("step", {}).items() if id in steps or id not in {*blocks(), *OLD_STEPS}}
    merged = {id: tables.get(id, {}) | mine.get(id, {}) for id in tables.keys() | mine.keys() if id not in cell.get("drop", [])}
    expanded = expand({k: v for k, v in base.items() if k != "step"} | {"steps": steps} | ({"step": merged} if merged else {}), cell.get("pipeline", "ticket"), lend)
    for step in expanded["steps"]:
        if step["kind"] != "agent":  # a repo's command step named security has no reviewer to hold to a rubric
            step.pop("rubric", None)
    pipeline = validate(expanded)
    if "rounds" in cell:
        for step in pipeline["steps"]:
            for rule in step.get("then", {}).values():
                if rule.get("goto") == "build" and step["kind"] != "copilot":
                    rule["max"] = cell["rounds"]
    for step in pipeline["steps"]:
        if step["id"] == "ai-review" and cell.get("reviewer_models"):
            step["panel"] = cell["reviewer_models"]  # features/panel.md
    return pipeline


def table(repo: dict[str, Any], path: Path | None = None, repo_name: str = "") -> dict[str, tuple[dict[str, Any], dict[str, Any], bool]]:
    """Each cell with its settings, its pipeline and whether the repo replaced it. A bad cell raises."""
    mine = overrides(repo)
    cells = {name: mine.get(name, cell) for name, cell in shipped().items()}
    return {name: (cell, build(name, cell, path, repo_name), name in mine) for name, cell in cells.items()}


def cell_of(repo: dict[str, Any], size: str, risk: str = RISK, floor: str = "") -> tuple[str, dict[str, Any], bool]:
    """The cell a work item of this size, risk and floor gets: its name, settings and whether the repo replaced it."""
    name = raise_to(cell_for(size, risk), floor)
    mine = overrides(repo)
    return name, mine.get(name, shipped()[name]), name in mine


def choose(repo: dict[str, Any], size: str, risk: str = RISK, path: Path | None = None, repo_name: str = "", floor: str = "") -> tuple[str, dict[str, Any], dict[str, Any], bool]:
    """The work item's cell, raised to its floor and built alone, so one bad cell only stops the work items that reach it: its name, settings, pipeline and whether the repo replaced it."""
    name, cell, replaced = cell_of(repo, size, risk, floor)
    try:
        built = build(name, cell, path, repo_name)
    except PipelineError as bad:
        if str(bad).startswith(f"{where_of(name)}:"):
            raise
        raise PipelineError(f"{where_of(name)}: {bad}") from bad  # a step's settings are named by their pipeline alone
    return name, cell, built, replaced


def analysis(size: str, path: Path | None = None, repo_name: str = "") -> tuple[str, dict[str, Any], dict[str, Any]]:
    """An analysis work item's cell, settings and pipeline. A work item with no size gets M's."""
    size = size if size in SIZES else UNSIZED
    cell = tomllib.loads(ANALYSIS.read_text(encoding="utf-8"))[size]
    return f"analysis-{size}", cell, build(f"analysis-{size}", cell | {"pipeline": "analysis"}, path, repo_name)


def stand_in(repo: dict[str, Any], name: str, path: Path | None = None, repo_name: str = "") -> str:
    """The pipeline that runs for medium or large: the one the repo's key names, or else your own file under the old name, where you have none under the new one. Any other name is itself. An old name with no file of yours comes back as the new one."""
    if (key := REPO_KEYS.get(RENAMED.get(name, name))) in repo:
        name = repo[key]
    elif pipeline_source(name, path, repo_name) == "workshop":
        name = next((old for old, new in RENAMED.items() if new == name and pipeline_source(old, path, repo_name) != "workshop"), name)
    return renamed(name, path, repo_name)


def preparing(repo: dict[str, Any], size: str, risk: str, path: Path | None = None, repo_name: str = "") -> str:
    """The pipeline that prepares a new work item, or none. It's what the cell's prepare names, as stand_in changes it. A replaced cell that doesn't set prepare takes the shipped cell's own. A repo with its own pipeline skips the table, so size alone decides."""
    name = shipped()[cell_for(size)]["prepare"]
    if "pipeline" not in repo:
        cell_name, cell, _ = cell_of(repo, size, risk)
        check(cell_name, cell)
        name = cell.get("prepare", shipped()[cell_name]["prepare"])
    return stand_in(repo, name, path, repo_name)


def can_prepare(name: str, pipeline: dict[str, Any], path: Path | None = None, repo_name: str = "") -> None:
    """Refuses your own small, medium or large that doesn't end in `queue`. It's a delivery pipeline that happens to have the name, and its build agent would start on a work item you only meant to prepare."""
    if name in ("small", *REPO_KEYS) and pipeline["steps"][-1]["id"] != "queue":
        raise PipelineError(f"{name}.toml from {pipeline_source(name, path, repo_name)} can't prepare a work item, as its last step isn't queue. Workshop prepares work items with the pipelines small, medium and large. Rename your file and each setting that names it, or make queue its last step.")
