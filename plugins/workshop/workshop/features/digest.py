"""The weekly digest: at most five findings from the stats and the latest export, each with one action you pick or skip."""

import json
from collections.abc import Callable
from pathlib import Path
from statistics import median
from typing import Any

from ..engine import Engine
from ..launch import work_of
from ..shell import ToolError
from ..stats import stats_data
from . import Command

DIGEST = "digest.json"  # the week's findings, and how you answered each
EVERY = 7 * 24 * 3600
MOST = 5
MIN_COUNT = 2  # a cause or a stop kind seen fewer times than this is no pattern
MIN_SHARE = 0.4  # the part of all spend one step must hold to be worth a finding
OUTLIER = 2  # times the median cost of a work item
MIN_WORK_ITEMS = 3
MIN_JUDGED = 5  # shadow verdicts a source needs before its agreement means anything
AGREED = 0.8
SENDERS = {"you": "your review feedback"}


def share_of(counts: dict[str, int], name: str) -> float:
    return counts[name] / sum(counts.values())


def send_backs(data: dict[str, Any], _: dict[str, Any]) -> list[dict[str, Any]]:
    counts = data["sent_back"]
    top = next(iter(counts), "")
    if not top or counts[top] < MIN_COUNT:
        return []
    who = SENDERS.get(top, f"the {top} step")
    return [{"source": "send-backs", "weight": share_of(counts, top), "finding": f"{who.capitalize()} sent work back {counts[top]} times, {share_of(counts, top):.0%} of all send-backs.", "action": f"Read what {who} said in the last few rounds. Add one line to the repo's standards or the step's prompt that stops the commonest one."}]


def spend(data: dict[str, Any], _: dict[str, Any]) -> list[dict[str, Any]]:
    usd = {step: row["usd"] for step, row in data["by_step"].items() if row["usd"] > 0}
    top = max(usd, key=lambda step: usd[step], default="")
    if not top or share_of(usd, top) < MIN_SHARE:
        return []
    return [{"source": "spend", "weight": share_of(usd, top), "finding": f"The `{top}` step holds {share_of(usd, top):.0%} of all spend, ${usd[top]:.2f}.", "action": f"Check the profile for `{top}` in `profiles.toml`. Try a cheaper model or a lower effort for it on one work item."}]


def stops(data: dict[str, Any], _: dict[str, Any]) -> list[dict[str, Any]]:
    counts = data["stops"]
    top = next(iter(counts), "")
    if not top or counts[top] < MIN_COUNT:
        return []
    return [{"source": "stops", "weight": share_of(counts, top), "finding": f"Runs stopped {counts[top]} times for `{top}`, {share_of(counts, top):.0%} of all stops.", "action": f"Run `workshop explain` on the last run that stopped for `{top}`. Add a rule or a standing decision that clears it."}]


def shadow(_: dict[str, Any], export: dict[str, Any]) -> list[dict[str, Any]]:
    low = [row for row in export.get("shadow", []) if row.get("agreement") is not None and row["judged"] >= MIN_JUDGED and row["agreement"] < AGREED]
    if not low:
        return []
    worst = min(low, key=lambda row: row["agreement"])
    return [{"source": "shadow", "weight": 1 - worst["agreement"], "finding": f"The shadow check agreed with you on {worst['agreement']:.0%} of {worst['judged']} verdicts for `{worst['source']}`.", "action": f"Read the {worst['false_approvals']} false approvals and {worst['missed_savings']} missed savings in `workshop stats`. Keep auto-approve off for `{worst['source']}` until they fall."}]


def outliers(data: dict[str, Any], _: dict[str, Any]) -> list[dict[str, Any]]:
    cost = {name: row["usd"] for name, row in data["by_ticket"].items() if row["usd"] > 0}
    if len(cost) < MIN_WORK_ITEMS:
        return []
    middle = median(cost.values())
    top = max(cost, key=lambda name: cost[name])
    if cost[top] <= OUTLIER * middle:
        return []
    return [{"source": "outliers", "weight": 1 - middle / cost[top], "finding": f"`{top}` cost ${cost[top]:.2f}, over {OUTLIER} times the median of ${middle:.2f}.", "action": f"Run `workshop explain {top}` and find the round that spent most. Decide if the work item needed a split."}]


SHADOW_KEYS = ("source", "judged", "agreement", "false_approvals", "missed_savings")


def latest_export(root: Path) -> dict[str, Any]:
    """The newest export, or nothing where there is none, it can't be read or it has the wrong shape."""
    files = sorted((root / "shares").glob("stats-share-*.json"))
    try:
        export = json.loads(files[-1].read_text(encoding="utf-8")) if files else {}
    except (OSError, ValueError):
        return {}
    rows = export.get("shadow", []) if isinstance(export, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) and all(key in row for key in SHADOW_KEYS) for row in rows):
        return {}
    return export


def build(data: dict[str, Any], export: dict[str, Any]) -> list[dict[str, Any]]:
    found = [one for source in (send_backs, spend, stops, shadow, outliers) for one in source(data, export)]
    ranked = sorted(found, key=lambda one: -one.pop("weight"))[:MOST]
    return [one | {"id": number, "state": "pending"} for number, one in enumerate(ranked, 1)]


def consult(engine: Engine, cfg: dict[str, Any]) -> dict[str, Any] | None:
    """Reads only local files and takes no lock. One digest a week: an empty week is recorded too, so the reading isn't repeated each tick."""
    now = engine.clock()
    if now - engine.store.read(DIGEST).get("made", 0) < EVERY:
        return None
    return {"made": now, "findings": build(stats_data(engine.store.history(), work_of(cfg)), latest_export(engine.store.root))}


def settle(engine: Engine, found: dict[str, Any]) -> None:
    """Writes first, so a failed notification doesn't bring the week's digest back."""
    if engine.clock() - engine.store.read(DIGEST).get("made", 0) < EVERY:
        return
    engine.store.write(DIGEST, found)
    if found["findings"]:
        engine.tools.notify("Workshop: your weekly digest", "Run `workshop digest`.")


def cards(engine: Engine) -> str:
    state = engine.store.read(DIGEST)
    found = [one for one in state.get("findings", []) if one["state"] == "pending"]
    lines = [f"{one['id']}. {one['finding']}\nAction: {one['action']}\n`workshop digest go {one['id']}` records your pick, `workshop digest no {one['id']}` skips it." for one in found]
    return "\n\n".join(lines) or "No findings are waiting."


def decide(engine: Engine, word: str, number: str) -> str:
    """Your go or no on a finding. Neither files anything: a go records the pick and says the action to run."""
    state = engine.store.read(DIGEST)
    one = next((one for one in state.get("findings", []) if str(one["id"]) == number and one["state"] == "pending"), None)
    if one is None or word not in ("go", "no"):
        raise ToolError("Say `workshop digest go <number>` or `no <number>`, with the number of a finding that's waiting.")
    one["state"] = word
    engine.store.write(DIGEST, state)
    return f"Picked. Nothing is filed: {one['action']}" if word == "go" else "Skipped."


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    if len(argv) == 1:
        print(cards(engine))
    else:
        locked(lambda: print(decide(engine, argv[1], argv[2] if len(argv) > 2 else "")))


COMMANDS = {"digest": Command("digest [go|no <number>]", 0, command)}
