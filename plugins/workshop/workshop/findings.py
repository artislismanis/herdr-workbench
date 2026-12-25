"""Every finding a run's review raised, and what became of each, kept in the run's folder. It's what the outcome events are logged from, and what stops a settled finding being raised again."""

import json
import re
from pathlib import Path
from typing import Any

FILE = "findings.json"
OLD_FAULTS = "old-faults.json"  # each work item filed or linked for a `pre-existing` finding: features/pre_existing.md
SETTLED = ("fixed", "dropped", "disputed", "accepted")
OUTCOMES = (*SETTLED, "open")
FINDING_CAUSES = ("plan", "build", "test", "ticket", "narrow format")  # what caused a blocking finding, as its reviewer says: features/odd_cases.md
UNKNOWN = "unknown"
NAMED = re.compile(r"(?<![\w/.@+-])(/?[\w.@+-]+(?:/[\w.@+-]+)*):\d+")  # the path of a "path:line"

Ledger = dict[str, dict[str, Any]]


def load(path: Path) -> Ledger:
    """A bad file means nothing is known, not a stop."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def save(path: Path, ledger: Ledger) -> None:
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    partial.replace(path)


def named(text: str) -> list[str]:
    return sorted(set(NAMED.findall(text)))


def untouched(names: list[str], changed: list[str], work: Path) -> bool:
    """Whether the code a finding is about is as it was. Any doubt says no, as hiding a bug is worse than a round spent on a repeat: a name may be only the end of a path, and one that names no file can't be told."""
    names = [name.removeprefix(f"{work}/") for name in names]
    if any(path == name or path.endswith(f"/{name}") for name in names for path in changed):
        return False
    return any((work / name).is_file() for name in names)


def key(step: str, id: str) -> str:
    """Where a finding sits in the ledger, as each reviewer numbers its own. ai-review's is the bare id, as ledgers already written have it."""
    return id if step == "ai-review" else f"{step}:{id}"


def _entry(ledger: Ledger, finding: dict[str, str], step: str, round_: int, model: str) -> dict[str, Any]:
    return ledger.setdefault(key(step, finding["id"]), {"id": finding["id"], "kind": finding["kind"], "summary": finding["summary"], "files": [], "step": step, "round": round_, "model": model, "outcome": "", "reason": "", "settled": 0, "tree": "", "logged": False})


def noted(entry: dict[str, Any]) -> int:
    """The round a finding became a `note`: the one that raised it, or a later one that changed its kind."""
    return entry.get("noted", entry["round"])


def _caused(entry: dict[str, Any], finding: dict[str, Any]) -> None:
    """A round that gives no cause keeps an earlier round's."""
    if finding.get("cause", UNKNOWN) != UNKNOWN:
        entry["cause"] = finding["cause"]


def _settle(entry: dict[str, Any], outcome: str, reason: str, round_: int, tree: str) -> None:
    entry.update(outcome=outcome, reason=reason, settled=round_, tree=tree)


def take(ledger: Ledger, step: str, round_: int, model: str, tree: str, found: list[dict[str, str]], blocks_of: dict[str, str], closed: dict[str, tuple[str, str]], dropped: list[dict[str, Any]]) -> None:
    """Adds a round's report to the ledger. Taking the same round again changes nothing."""
    for finding in found:
        entry = _entry(ledger, finding, step, round_, model)
        if entry["outcome"] and entry["settled"] < round_:  # raised again, so it isn't settled after all
            entry.update(outcome="", reason="", settled=0, tree="")
        if finding["kind"] == "note" != entry["kind"]:
            entry["noted"] = round_
        entry.update(kind=finding["kind"], summary=finding["summary"])  # a `needs you` becomes `blocking` once answered
        _caused(entry, finding)
        entry["files"] = sorted({*entry["files"], *named(blocks_of.get(finding["id"], ""))})
    for drop in dropped:  # by the check of new blocking findings, so it was one
        entry = _entry(ledger, drop | {"kind": "blocking"}, step, round_, model)
        _caused(entry, drop)
        if entry["outcome"] not in SETTLED:
            entry["files"] = sorted({*entry["files"], *drop.get("files", [])})
            _settle(entry, "dropped", drop["reason"], round_, tree)
    for name, (how, reason) in closed.items():
        entry = ledger.get(key(step, name))
        noted = entry and (entry["kind"], entry["outcome"]) == ("note", "accepted")  # by a pass, so a later round can still close it
        if entry and (noted or entry["outcome"] not in SETTLED):
            _settle(entry, "dropped" if how == "withdrawn" else how, reason, round_, tree)


def finish(ledger: Ledger, how: str, reason: str, round_: int = 0, tree: str = "", step: str = "") -> None:
    """Settles what's left as the run moves on: `passed` by the review, `waved` through by a person, or `ended` without finishing. A pre-existing finding is handed on, not settled here. With `step`, only that reviewer's."""
    for entry in ledger.values():
        if entry["outcome"] or step and entry["step"] != step:
            continue
        accepted = entry["kind"] != "pre-existing" and (how == "waved" or how == "passed" and entry["kind"] == "note")
        _settle(entry, "accepted" if accepted else "open", reason, round_ or entry["round"], tree)


def unlogged(ledger: Ledger) -> list[dict[str, Any]]:
    """The outcomes not yet logged, marked as logged. Once each, however often a step's end runs."""
    due = [entry for entry in ledger.values() if entry["outcome"] and not entry["logged"]]
    for entry in due:
        entry["logged"] = True
    return due
