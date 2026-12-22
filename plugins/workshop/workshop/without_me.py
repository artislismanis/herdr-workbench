"""Who a merge is for, and what each repo lets workshop merge without a person: features/without_me.md."""

import sys
from collections.abc import Mapping
from typing import Any

from .engine import STOPS, Engine, ci_state
from .engine_base import unfinished
from .launch import acts_of, prepare_source
from .pipeline import RISKS, SIZES
from .shell import Offline, ToolError


def by_person(command: str, via: str, environ: Mapping[str, str]) -> bool:
    """Whether a person ran this command: a key on the board, or a terminal that no Claude session runs in. Anything else, the tick included, counts as the lead."""
    if command in ("tick", "advance"):
        return False
    return via == "board" or not environ.get("CLAUDECODE") and sys.stdin is not None and sys.stdin.isatty()


def allowed(cfg: Mapping[str, Any], name: str, act: str) -> list[str]:
    return cfg["repos"][name].get("without_me", {}).get(act, [])


def cell_now(engine: Engine, cfg: dict[str, Any], name: str, tickets: dict[str, list[str]], began: str = "") -> str:
    """The cell of the tickets a PR is for, given each one's labels: the highest size and risk in them, chosen at prepare or in the cell a run started with. Empty where a ticket has no size or no risk from a label or prepare."""
    source = prepare_source(cfg, name)
    start = set(began.split("-"))
    sizes, risks = start & set(SIZES), start & set(RISKS)
    for key, labels in tickets.items():
        held = {label.lower() for label in labels}
        its = {size for size in SIZES if source._size_label(size).lower() in held} | {engine.store.sized(name, key)} - {""}
        own = {risk for risk in RISKS if source._risk_label(risk).lower() in held} | {engine.store.rated(name, key)} - {""}
        if not its or not own:
            return ""
        sizes, risks = sizes | its, risks | own
    return f"{max(sizes, key=SIZES.index)}-{max(risks, key=RISKS.index)}" if tickets else ""


def pr_cell(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> tuple[str, str]:
    """What the PR is for, in words, and its cell: from the ticket of the run that opened it, or else from the tickets GitHub says it closes."""
    if run := next((run for run in engine.store.all() if run.pr == url and not (run.on_a_pr or run.solo or run.independent)), None):
        return run.key, cell_now(engine, cfg, name, {run.key: prepare_source(cfg, name).ticket.labels(run.key)}, run.cell)
    tickets = engine.tools.closes(url)
    return f"{url} closes {' and '.join(tickets) or 'no ticket'}, which", cell_now(engine, cfg, name, tickets)


def merge_check(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> tuple[str, list[str]]:
    """Why this PR can't merge without a person, or nothing where the repo allows it, and the cell of each PR that would land with it."""
    if not (listed := allowed(cfg, name, "merge")):
        return f"repos.{name}.without_me allows no merge", []
    if "merge" not in acts_of(cfg):
        return "`[lead] act` leaves out merge", []
    cells = []
    for layer in engine.tools.layers(url):
        what, cell = pr_cell(engine, cfg, name, layer)
        if not cell:
            return f"{what} has no size or no risk", []
        if cell not in listed:
            return f"{what} is {cell}, which repos.{name}.without_me.merge leaves out", []
        cells.append(cell)
    return "", cells


def merge_refusal(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> str:
    return merge_check(engine, cfg, name, url)[0]


def not_ready(engine: Engine, url: str, admin: bool) -> str:
    """What a merge with no person still waits for: a review the branch rules ask for, unless `admin` skips it, and the checks, draft state and threads of each layer below it."""
    layers = engine.tools.layers(url)
    base = engine.tools.stack_base(url) if len(layers) > 1 else engine.tools.pr_state(url, fresh=True)["baseRefName"]
    decisions = {layer: "" if admin else engine.tools.pr_state(layer, fresh=True)["reviewDecision"] for layer in layers}
    if waits := [layer for layer, decision in decisions.items() if decision not in ("", "APPROVED")]:
        return f"{waits[0]} isn't approved"
    if not admin and "" in decisions.values():
        try:
            asked = engine.tools.review_asked(url, base)
        except Offline:
            raise
        except STOPS as failed:
            return f"workshop can't read whether {base} asks for a review: {failed}"
        if asked:
            return f"{next(layer for layer, decision in decisions.items() if not decision)} isn't approved"
    if len(layers) == 1:
        return ""
    needed = set(engine.tools.required_checks(url, base))
    for layer in layers[:-1]:
        checks = engine.tools.checks(layer)[1]
        if ci_state(checks) == "failed" or unfinished(checks) or not checks or needed - {check["name"] for check in checks}:
            return f"the checks of {layer} haven't all passed"
        if engine.tools.pr_state(layer, fresh=True)["isDraft"]:
            return f"{layer} is a draft"
        if engine.tools.open_threads(layer):
            return f"{layer} has an open thread"
    return ""


def alone(engine: Engine, pending: dict[str, Any] | None) -> bool:
    """Whether no person's go covers this code: none gave one, or theirs was for the code before a conflict fix."""
    return not engine.person and not (pending and not pending.get("lead") and not pending.get("fixed"))


def skips_review(engine: Engine, cfg: dict[str, Any], name: str, url: str, pending: dict[str, Any] | None) -> bool:
    """Whether the merge uses the admin override. Raises where it needs a person and has none."""
    if not alone(engine, pending):
        return cfg["repos"][name].get("merge") == "admin"
    why, cells = merge_check(engine, cfg, name, url)
    if why:
        raise ToolError(f"{url} waits for you: {why}. Press M on the board, or run workshop merge in your own terminal.")
    return set(cells) <= set(allowed(cfg, name, "admin"))
