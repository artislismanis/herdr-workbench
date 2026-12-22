"""Who a merge is for, and what each repo lets workshop merge without a person: features/without_me.md."""

import os
import sys
from collections.abc import Mapping
from typing import Any

from .engine import Engine
from .launch import acts_of, prepare_source
from .pipeline import RISKS, SIZES
from .shell import ToolError


def by_person(command: str, via: str, environ: Mapping[str, str]) -> bool:
    """Whether a person ran this command: a key on the board, or a terminal that no Claude session runs in. Anything else, the tick included, counts as the lead."""
    if command in ("tick", "advance"):
        return False
    return via == "board" or not environ.get("CLAUDECODE") and sys.stdin is not None and sys.stdin.isatty()


def allowed(cfg: Mapping[str, Any], name: str, act: str) -> list[str]:
    return cfg["repos"][name].get("without_me", {}).get(act, [])


def cell_now(engine: Engine, cfg: dict[str, Any], name: str, key: str, began: str = "") -> str:
    """The ticket's cell, from the highest size and risk in its labels, chosen at prepare or in the cell its run started with. Empty where neither a label nor prepare gives one of the two."""
    source = prepare_source(cfg, name)
    held = {label.lower() for label in source.ticket.labels(key)}
    sizes = {size for size in SIZES if source._size_label(size).lower() in held} | {engine.store.sized(name, key)} - {""}
    risks = {risk for risk in RISKS if source._risk_label(risk).lower() in held} | {engine.store.rated(name, key)} - {""}
    if not sizes or not risks:
        return ""
    start = set(began.split("-"))
    return f"{max(sizes | start & set(SIZES), key=SIZES.index)}-{max(risks | start & set(RISKS), key=RISKS.index)}"


def merge_check(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> tuple[str, str]:
    """Why this PR can't merge without a person, or nothing where the repo allows it, and the PR's cell."""
    if not (cells := allowed(cfg, name, "merge")):
        return f"repos.{name}.without_me allows no merge", ""
    if "merge" not in acts_of(cfg):
        return "`[lead] act` leaves out merge", ""
    ticket = next((run for run in engine.store.all() if run.pr == url and not (run.on_a_pr or run.solo or run.independent)), None)
    if ticket is None:
        return "no run of workshop opened it, so it has no ticket to rate", ""
    if engine.tools.in_stack(url):
        return "it's in a stack, whose lower PRs would merge with it", ""
    if not (cell := cell_now(engine, cfg, name, ticket.key, ticket.cell)):
        return f"{ticket.key} has no size or no risk", ""
    return "" if cell in cells else f"{ticket.key} is {cell}, which repos.{name}.without_me.merge leaves out", cell


def merge_refusal(engine: Engine, cfg: dict[str, Any], name: str, url: str) -> str:
    return merge_check(engine, cfg, name, url)[0]


def alone(engine: Engine, pending: dict[str, Any] | None) -> bool:
    """Whether no person's go covers this code: none gave one, or theirs was for the code before a conflict fix."""
    return not engine.person and not (pending and not pending.get("lead") and not pending.get("fixed"))


def skips_review(engine: Engine, cfg: dict[str, Any], name: str, url: str, pending: dict[str, Any] | None) -> bool:
    """Whether the merge uses the admin override. Raises where it needs a person and has none."""
    if not alone(engine, pending):
        return cfg["repos"][name].get("merge") == "admin"
    why, cell = merge_check(engine, cfg, name, url)
    if why:
        raise ToolError(f"{url} waits for you: {why}. Press M on the board, or run workshop merge in your own terminal.")
    return cell in allowed(cfg, name, "admin")
