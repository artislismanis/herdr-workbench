"""What each repo lets happen without a person, from `[repos.<name>.without_me]`. With no table, nothing does."""

from collections.abc import Mapping
from typing import Any

from ..doctor import Result
from ..launch import acts_of
from ..pipeline import RISKS, SIZES
from ..profiles import CELLS
from ..without_me import allowed

LISTS = ("merge", "admin")


def check_config(cfg: Mapping[str, Any]) -> str:
    for name, repo in cfg.get("repos", {}).items():
        where, table = f"repos.{name}.without_me", repo.get("without_me", {})
        if not isinstance(table, dict) or set(table) - set(LISTS):
            return f"{where} must be a table that holds only {', '.join(LISTS)}"
        for act, cells in table.items():
            if not isinstance(cells, list) or not all(cell in CELLS for cell in cells):
                return f"{where}.{act} must be a list of cells from {', '.join(CELLS)}"
        if extra := [cell for cell in table.get("admin", []) if cell not in table.get("merge", [])]:
            return f"{where}.admin has {', '.join(extra)}, which {where}.merge leaves out"
    return ""


def in_words(cells: list[str]) -> str:
    """High risk first, then the biggest."""
    ranked = sorted(set(cells), key=lambda cell: [-order.index(part) for part, order in zip(cell.split("-")[::-1], (RISKS, SIZES))])
    return ", ".join("{} at {} risk".format(*cell.split("-")) for cell in ranked) or "nothing"


def doctor(cfg: dict[str, Any]) -> list[Result]:
    off = "" if "merge" in acts_of(cfg) else " once `[lead] act` has merge"
    found = []
    for name, repo in cfg.get("repos", {}).items():
        cells, admin = allowed(cfg, name, "merge"), allowed(cfg, name, "admin")
        alone_too = f"workshop merges {in_words(cells)}{off}. Of those, {in_words(admin)} without a review by others" if cells else "only you merge"
        yours = "skips" if repo.get("merge") == "admin" else "needs"
        found.append(Result(f"{name}: without you", True, note=f"{alone_too}. Your own merge {yours} a review by others"))
    return found
