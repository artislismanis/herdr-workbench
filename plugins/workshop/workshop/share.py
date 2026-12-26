"""`workshop stats --share`: one JSON file of aggregates, to carry from one machine to another. Built up from an allowlist of fields, never by filtering the events: every text value is from a fixed list that ships with workshop, or is a `repo-N`, a date, or a version or commit hash, and anything else is `other`. docs/reference/field-stats.md explains each field."""

import json
import re
import tomllib
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from math import ceil
from pathlib import Path
from statistics import median
from typing import Any

from . import cost
from .causes import CAUSES, CAUSE_SOURCES, FINDING_CAUSES, UNKNOWN
from .doctor import RANK
from .engine_base import AFTER_MERGE_STEP, LIVE_CHECK_STEP, RESTACK_STEP
from .findings import OUTCOMES
from .pipeline import EFFORTS, OLD_STEPS, PREPARES, RISKS, SHIPPED, SIZES, blocks
from .reason_codes import KINDS
from .events import came_back
from .shell import ToolError, run
from .stats import _by, _causes, _count, _drafted, _staged, analysed, _finding_figures, _headline, _score_figures, _senders, _stops, _work_item_of, _totals, outside_by_split, shadow_verdicts
from .usage import spent_at

SPREAD = ("n", "median", "p90", "max")  # a figure's sample size, median, nearest-rank 90th percentile and largest
FIELDS = {
    "schema", "exported", "since", "first_day", "last_day", "workshop_version", "claude_code_version",
    "models[].model", "models[].rounds",
    "tickets.finished", "tickets.other_runs_finished", "analysis.finished", "analysis.cost_usd", "tickets.unpriced", "tickets.cost_usd", "tickets.rounds", "tickets.minutes",
    "cells[].cell", "cells[].tickets", "cells[].cost_usd", "cells[].rounds", "cells[].minutes",
    "repos[].repo", "repos[].tickets", "repos[].cost_usd",
    "send_backs[].by", "send_backs[].count", "your_review_reworks", "send_back_causes[].source", "send_back_causes[].cause", "send_back_causes[].count",
    "finding_causes[].cause", "finding_causes[].count",
    "interventions[].what", "interventions[].count",
    "stops[].kind", "stops[].count",
    "steps[].step", "steps[].rounds", "steps[].cost_usd", "steps[].turns", "steps[].peak_context",
    "splits.count", "splits.parts", "splits.spend_usd", "splits.wall_minutes", "splits.files_outside_plan",
    "shadow[].source", "shadow[].judged", "shadow[].matched", "shadow[].false_approvals", "shadow[].missed_savings", "shadow[].restacked", "shadow[].agreement",
    "prepare[].size", "prepare[].style", "prepare[].cost_usd", "prepare[].minutes",
    "first_pass.tickets", "first_pass.first_pass", "first_pass.first_pass_machine",
    *(f"findings.{table}[].{field}" for table, name in (("by_kind", "kind"), ("by_model", "model")) for field in (name, "total", *OUTCOMES, "fixed_share", "noise_share")),
    *(f"scores[].{table}[].{field}" for table, name in (("by_repo", "repo"), ("by_model", "model"), ("by_week", "week")) for field in (name, "scored", "passed", "pass_share", "mean_score")),
    "scores[].scorer",
    *(f"arms[].{field}" for field in ("step", "arm", "model", "runs", "rounds", "verdicts", "passed", "pass_rate", "stops", "failed_starts", "second_checks", "second_check_bugs", "ci_failures", "follow_up_fixes", "cost_usd", "minutes", "unpriced", "effort")),
    *(f"versions[].{field}" for field in ("version", "cell", "first_day", "runs", "rounds", "verdicts", "passed", "pass_rate", "cost_usd", "minutes", "unpriced", "judged", "matched", "false_approvals", "missed_savings")),
    "acceptance_tests.rounds", "acceptance_tests.cost_usd", "acceptance_tests.proof_hidden_test_failed", "acceptance_tests.proof_other", "acceptance_tests.proof_not_recorded",
}  # the dotted path of each field, `[]` for a list of records. A figure that is a spread has no fields under it in this list
PSEUDO = ("chat", "workshop")  # repos that are no repo of yours, so they get no number
NOT_A_WORK_ITEM = re.compile(r"(?:ci|conflict|reply|pr)-\d+|sweep-.+-\d{8}")  # runs on a PR, a review and a sweep also log `finished`, under the keys launch.py gives them
WHAT = {"answer", "retry", "rethink", "override", "drop", "resume", "approve", "reject", "talk", "over-cap", "restart", "your-review"}
STEPS = {*blocks(), *PREPARES, *OLD_STEPS, "principal", "lead", "operator", "score", "your-review", "handover", "size", "risk", "cause", "publish", AFTER_MERGE_STEP["id"], LIVE_CHECK_STEP["id"], RESTACK_STEP["id"]}  # OLD_STEPS are in old logs. The last five and publish are defined in code, not in a pipeline
SOURCES = {"ticket", *(path.stem.removeprefix("sweep-") for path in SHIPPED.glob("sweep-*.toml"))}
CELLS = {f"{size}-{risk}" for size in SIZES for risk in RISKS} | {f"analysis-{size}" for size in SIZES} | {"none"}
MODELS = set(cost.RATES)
STOP_KINDS = {kind for kind, _ in KINDS} | {"other"}
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
WEEK = re.compile(r"\d{4}-W\d{2}")
VERSION = re.compile(r"[0-9a-f]{12}")  # as features/versions.py makes it
KINDS = {"blocking", "note", "needs you", "pre-existing"}
STYLES = ("drafted", "talked", "staged")  # how a work item was prepared, in the order its rows come at each size
STEPS |= {step for path in SHIPPED.glob("*.toml") for step in tomllib.loads(path.read_text(encoding="utf-8"))["steps"]}


def word(value: object, allowed: set[str]) -> str:
    return value if isinstance(value, str) and value in allowed else "other"


def spread(values: list[float]) -> dict[str, Any]:
    """Null, not 0, where there is nothing to work it out from."""
    found = sorted(values)
    if not found:
        return {"n": 0, "median": None, "p90": None, "max": None}
    return {"n": len(found), "median": round(median(found), 4), "p90": round(found[ceil(0.9 * len(found)) - 1], 4), "max": round(found[-1], 4)}


def parse(args: list[str], as_json: bool = False) -> tuple[bool, str, str]:
    """Whether to share, from which day, and what's wrong with the words, if anything."""
    if as_json:
        return False, "", "--share writes a file, so it doesn't take --json"
    since, asked, share = "", False, False
    words = iter(args)
    for found in words:
        if found == "--share":
            share = True
        elif found == "--since" or found.startswith("--since="):
            asked = True
            since = found.removeprefix("--since=") if "=" in found else next(words, "")
        else:
            return False, "", f"stats --share doesn't take {found}"
    if asked:
        if not DAY.fullmatch(since):
            return False, "", "--since takes a date, such as 2026-12-01"
        try:
            date.fromisoformat(since)
        except ValueError:
            return False, "", "--since takes a date, such as 2026-12-01"
        if not share:
            return False, "", "--since goes with --share"
    return share, since, ""


def versions() -> tuple[str | None, str | None]:
    """Workshop's commit and Claude Code's version as they are now, null for one that can't be read."""
    return _read(r"\b[0-9a-f]{40}\b", "git", "-C", str(Path(__file__).parent), "rev-parse", "HEAD"), _read(r"\b\d+\.\d+\.\d+\b", "claude", "--version")


def _read(pattern: str, *argv: str) -> str | None:
    try:
        found = re.search(pattern, run(*argv))
    except (OSError, ToolError):
        return None
    return found[0] if found else None


def _work_items(events: list[dict[str, Any]], numbers: dict[str, str], since: str) -> tuple[set[tuple[str, str]], int, set[tuple[str, str]]]:
    """The work item deliveries that finished in the window, how many other runs did (on a PR, a review or a sweep), and the analysis runs, counted apart."""
    finished = {(e["repo"], e["key"]): e["at"][:10] for e in events if e["type"] == "finished" and e["repo"] in numbers}
    paid = {(e["repo"], e["key"]) for e in events if e["type"] == "spent" and not e.get("scorer")}  # a grade alone makes no work item
    found = {run for run in finished.keys() & paid if finished[run] >= since}
    analysis = found & analysed(events)
    work_items = {run for run in found if not NOT_A_WORK_ITEM.fullmatch(run[1])} - analysis
    return work_items, len(found) - len(work_items) - len(analysis), analysis


def _listed(counts: dict[str, int], allowed: set[str], name: str, count: str = "count") -> list[dict[str, Any]]:
    """Most first. Names outside the list are added up as `other`."""
    held: Counter[str] = Counter()
    for key, n in counts.items():
        held[word(key, allowed)] += n
    return [{name: key, count: n} for key, n in sorted(held.items(), key=lambda item: (-item[1], item[0]))]


def _steps(inside: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rounds: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in inside:
        if e["type"] == "spent" and e["repo"] != "chat" and (not e.get("check") or e.get("scorer")):  # a scorer's grade is a check, and is the one that shows
            rounds[word(e["step"], STEPS)].append(e)
    peaks: dict[str, list[int]] = defaultdict(list)
    for e in inside:
        if e["type"] == "step" and "peak_context" in e:
            peaks[word(e["step"], STEPS)].append(e["peak_context"])
    return [{"step": name, "rounds": len(rounds[name]), "cost_usd": spread([e["usd"] for e in rounds[name] if e["usd"] is not None]), "turns": spread([e["turns"] for e in rounds[name]]), "peak_context": spread(peaks[name])} for name in sorted(rounds.keys() | peaks.keys())]


def _arms(events: list[dict[str, Any]], since: str) -> list[dict[str, Any]]:
    """Sums, not spreads, so they add up across machines."""
    from .features.trial import rows  # here, as `workshop update` loads no feature file

    named = lambda step, model: (word(step, STEPS), word(model.removesuffix("[1m]"), MODELS | set(RANK)))  # noqa: E731
    allowed = {"arm": {"main", "trial"}, "effort": {"", *EFFORTS}}
    return [{("cost_usd" if name == "usd" else name): word(value, allowed[name]) if name in allowed else value for name, value in row.items()} for row in rows(events, since, named)]


def _by_version(events: list[dict[str, Any]], since: str) -> list[dict[str, Any]]:
    """The rows of `stats --by-version`, as sums."""
    from .features.versions import rows  # here, as `workshop update` loads no feature file

    named = lambda version, cell: (version if isinstance(version, str) and VERSION.fullmatch(version) else "other", word(cell, CELLS))  # noqa: E731
    return [{("cost_usd" if name == "usd" else name): value for name, value in row.items()} for row in rows(events, since, named)]


def _shadow(events: list[dict[str, Any]], since: str) -> list[dict[str, Any]]:
    judged: dict[str, Counter[str]] = defaultdict(Counter)
    for _, _, e, found in shadow_verdicts(events):  # over the whole log, as a verdict is judged by what came after it
        if e["at"][:10] >= since:
            judged[word(e["source"], SOURCES)].update(["restacked"] if found == "restacked" else ["judged", found])
    return [{"source": name, "judged": n["judged"], "matched": n["matched"], "false_approvals": n["false"], "missed_savings": n["missed"], "restacked": n["restacked"], "agreement": round(n["matched"] / n["judged"], 4) if n["judged"] else None} for name, n in sorted(judged.items())]


def _splits(events: list[dict[str, Any]], inside: list[dict[str, Any]], by_work_item: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """A split's spend and wall time cover the original work item and its parts, once each has finished."""
    began: dict[tuple[str, str], float] = {}
    ended: dict[tuple[str, str], float] = {}
    for e in events:
        run = (e["repo"], e["key"])
        began[run] = min(began.get(run, spent_at(e)), spent_at(e))
        if e["type"] == "finished":
            ended[run] = spent_at(e)
    parts, spend, wall = [], [], []
    for e in inside:
        if e["type"] == "split" and isinstance(e["parts"], list):
            runs = [(e["repo"], key) for key in [e["key"].removeprefix("prep-"), *e["parts"]]]
            parts.append(len(runs))
            if all(run in ended for run in runs):
                rows = [e for repo, key in runs for e in by_work_item[f"{repo}/{key}"]]
                if any(e["usd"] is not None for e in rows):  # a split with no priced round is left out, not costed at 0
                    spend.append(_totals(rows)["usd"])
                wall.append((max(ended[run] for run in runs) - min(began[run] for run in runs)) / 60)
    return {"count": len(parts), "parts": spread(parts), "spend_usd": spread(spend), "wall_minutes": spread(wall), "files_outside_plan": spread(outside_by_split([e for e in inside if e["type"] == "split"], events))}


def _prepare(events: list[dict[str, Any]], since: str) -> list[dict[str, Any]]:
    """What preparing cost and how long it took, from `sized` to the last `signed_off`, with drafting apart from talking at each size."""
    style = dict.fromkeys(_drafted(events), "drafted") | dict.fromkeys(_staged(events), "staged")
    sized: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    signed: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    prep: dict[tuple[str, str], float] = {}  # only for work items with a priced preparing round
    for e in events:
        work_item = (e["repo"], e["key"].removeprefix("prep-"))
        if e["type"] == "sized" and e["key"].startswith("prep-"):
            sized[work_item].append(e)
        elif e["type"] == "signed_off":
            signed[work_item].append(e)
        elif e["type"] == "spent" and e["key"].startswith("prep-"):
            if e["usd"] is not None:
                prep[work_item] = prep.get(work_item, 0) + e["usd"]
    found: dict[tuple[str, str], tuple[list[float], list[float]]] = {(size, kind): ([], []) for size in SIZES for kind in STYLES}
    for work_item, chosen in sized.items():
        if work_item in signed and chosen[-1]["size"] in SIZES and signed[work_item][-1]["at"][:10] >= since:  # the last size chosen, and the whole of the time to sign off
            costs, minutes = found[chosen[-1]["size"], style.get(work_item, "talked")]
            if work_item in prep:
                costs.append(prep[work_item])
            minutes.append((spent_at(signed[work_item][-1]) - spent_at(chosen[0])) / 60)
    return [{"size": size, "style": kind, "cost_usd": spread(found[size, kind][0]), "minutes": spread(found[size, kind][1])} for size in SIZES for kind in STYLES]


def _first_pass(events: list[dict[str, Any]], work_items: set[tuple[str, str]]) -> dict[str, int]:
    """The first two lines of `stats`, over the work items in the window only."""
    mine = [e for e in events if (e["repo"], e["key"]) in work_items]
    head, _, _ = _headline(mine, [e for e in mine if e["type"] == "spent"])
    return {"tickets": len(work_items), "first_pass": head["first_pass"], "first_pass_machine": head["first_pass_machine"]}


def _findings(inside: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Each name is made safe before the counts, so two names that both read `other` count as one row."""
    found = [e | {"kind": word(e.get("kind"), KINDS), "model": word(e["model"], MODELS) if e.get("model") else ""} for e in inside if e["type"] == "finding"]
    tables = _finding_figures(found)
    return {table: [{name: row, **n} for row, n in tables[table].items()] for table, name in (("by_kind", "kind"), ("by_model", "model"))}


def _scores(events: list[dict[str, Any]], inside: list[dict[str, Any]], numbers: dict[str, str]) -> list[dict[str, Any]]:
    """A scorer's name is free text, so each is numbered from its first grade in the whole log, as repos are."""
    names: dict[str, str] = {}
    for e in events:
        if e["type"] == "scored":
            names.setdefault(str(e["scorer"]), f"scorer-{len(names) + 1}")
    safe = [e | {"scorer": names[str(e["scorer"])], "repo": numbers.get(e["repo"], "other"), "step_model": word(e["step_model"], MODELS) if e.get("step_model") else "", "week": e["week"] if isinstance(e.get("week"), str) and WEEK.fullmatch(e["week"]) else "other"} for e in inside if e["type"] == "scored"]
    columns = {"by_repo": "repo", "by_model": "model", "by_week": "week"}
    return [{"scorer": scorer, **{table: [{columns[table]: row, **n} for row, n in rows.items()] for table, rows in tables.items()}} for scorer, tables in _score_figures(safe).items()]


def _proof_send_backs(events: list[dict[str, Any]], since: str) -> Counter[str]:
    """The sends back by `proof`, by whether a hidden acceptance test failed. A `proof` event from before the count was recorded says nothing."""
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    found: Counter[str] = Counter()
    for e in events:
        run = (e["repo"], e["key"])
        if e["type"] == "proof":
            latest[run] = e
        elif (back := came_back(e)) and back["by"] == "proof" and back.get("verdict") != "REJECTED" and e["at"][:10] >= since and run in latest:
            failed = latest[run].get("hidden_failed")
            found["not_recorded" if not isinstance(failed, int) else "hidden_test_failed" if failed else "other"] += 1
    return found


def _cause_counts(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Counts only. A cause outside the fixed list is `other`, so no note's words get in."""
    held: Counter[tuple[str, str]] = Counter()
    for source, counts in _causes(events).items():
        for cause, n in counts.items():
            held[word(source, set(CAUSE_SOURCES)), word(cause, {*CAUSES, *FINDING_CAUSES, UNKNOWN, "unset"})] += n
    return [{"source": source, "cause": cause, "count": n} for (source, cause), n in sorted(held.items(), key=lambda item: (item[0][0], -item[1], item[0][1]))]


def _finding_causes(inside: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from .features.odd_cases import figures  # here, as `workshop update` loads no feature file

    return _listed(figures(inside), {*FINDING_CAUSES, UNKNOWN}, "cause")


def build(events: list[dict[str, Any]], since: str, today: str, workshop: str | None, claude: str | None) -> dict[str, Any]:
    """The export, from the whole log and the day to start from, which is empty for all of it."""
    numbers: dict[str, str] = {}
    for e in events:  # from the whole log, so repo-1 stays the same repo as the window moves
        if e["repo"] not in PSEUDO:
            numbers.setdefault(e["repo"], f"repo-{len(numbers) + 1}")
    inside = [e for e in events if e["at"][:10] >= since]
    spent = [e for e in events if e["type"] == "spent" and e["repo"] in numbers]
    by_work_item = _by(spent, _work_item_of)  # preparing a work item is part of what it cost
    work_items, other_runs, analysis = _work_items(events, numbers, since)
    cells = {(e["repo"], e["key"]): word(e["cell"] or "none", CELLS) for e in events if e["type"] == "profiled"}  # the last one a run got

    def figures(runs: list[tuple[str, str]]) -> dict[str, Any]:
        rows = [by_work_item[f"{repo}/{key}"] for repo, key in runs]
        return {"cost_usd": spread([_totals(some)["usd"] for some in rows if any(e["usd"] is not None for e in some)]), "rounds": spread([_count([e for e in some if not e["key"].startswith("prep-")]) for some in rows]), "minutes": spread([_totals(some)["minutes"] for some in rows])}

    days = sorted(e["at"][:10] for e in inside)
    models: Counter[str] = Counter()
    for e in inside:
        if e["type"] == "spent" and e.get("model"):
            models[e["model"]] += int(e["repo"] != "chat" and not e.get("check"))  # a model used only for checks stays listed, with 0 rounds
    steps = _steps(inside)
    proof = _proof_send_backs(events, since)
    return {
        "schema": 2,
        "exported": today,
        "since": since or None,
        "first_day": days[0] if days else None,
        "last_day": days[-1] if days else None,
        "workshop_version": workshop,
        "claude_code_version": claude,
        "models": _listed(models, MODELS, "model", "rounds"),
        "tickets": {"finished": len(work_items), "other_runs_finished": other_runs, "unpriced": sum(_totals(by_work_item[f"{repo}/{key}"])["unpriced"] for repo, key in work_items), **figures(sorted(work_items))},
        "analysis": {"finished": len(analysis), "cost_usd": figures(sorted(analysis))["cost_usd"]},
        "cells": [{"cell": cell, "tickets": len(runs), **figures(runs)} for cell in sorted({cells.get(run, "none") for run in work_items}) for runs in [sorted(run for run in work_items if cells.get(run, "none") == cell)]],
        "repos": [{"repo": name, "tickets": len(runs), "cost_usd": figures(runs)["cost_usd"]} for repo, name in numbers.items() for runs in [sorted(run for run in work_items if run[0] == repo)]],
        "send_backs": _listed(_senders(inside), STEPS | {"you"}, "by"),
        "your_review_reworks": sum(e["type"] == "rework" for e in inside),
        "send_back_causes": _cause_counts(inside),
        "finding_causes": _finding_causes(inside),
        "interventions": _listed(Counter(e["what"] for e in inside if e["type"] == "intervened"), WHAT, "what"),
        "stops": _listed(_stops(inside), STOP_KINDS, "kind"),
        "steps": steps,
        "arms": _arms(events, since),
        "versions": _by_version(events, since),
        "splits": _splits(events, inside, by_work_item),
        "shadow": _shadow(events, since),
        "prepare": _prepare(events, since),
        "first_pass": _first_pass(events, work_items),
        "findings": _findings(inside),
        "scores": _scores(events, inside, numbers),
        "acceptance_tests": {
            "rounds": next((s["rounds"] for s in steps if s["step"] == "acceptance-tests"), 0),
            "cost_usd": next((s["cost_usd"] for s in steps if s["step"] == "acceptance-tests"), spread([])),
            "proof_hidden_test_failed": proof["hidden_test_failed"],
            "proof_other": proof["other"],
            "proof_not_recorded": proof["not_recorded"],
        },
    }


def write(root: Path, events: list[dict[str, Any]], since: str) -> Path:
    """The file, in a folder of its own, named by the day. A second export that day replaces it, so a day makes one file."""
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    folder = root / "shares"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"stats-share-{today}.json"
    path.write_text(json.dumps(build(events, since, today, *versions()), indent=2) + "\n", encoding="utf-8")
    return path.resolve()
