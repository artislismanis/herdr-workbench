"""What the leads cost for each merged work item: lead_cost.md."""

import fcntl
from collections import defaultdict
from pathlib import Path
from typing import Any

from .. import cost
from ..engine import Engine
from ..stats import _send_back_figures, _week
from ..usage import spent_at

STEP = "principal"  # apart from `lead`, whose spend counts toward the daily cap of the Operator
STATE, LOCK = "lead-cost.json", "lead-cost.lock"
EVERY = 60 * 60  # seconds between reads, as one reads every transcript of the Principal whole


def tick_last(engine: Engine, cfg: dict[str, Any], root: Path) -> None:
    collect(engine)


def collect(engine: Engine) -> None:
    """Logs each turn of the Principal and its helpers once, by its message id. The first read logs nothing, as those turns are older than the figure."""
    with (engine.store.root / LOCK).open("a") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return  # another tick is at it, and would log the same turns
        before, now = engine.store.read(STATE), engine.clock()
        if before and 0 <= now - before["at"] < EVERY:
            return
        seen = set(before.get("seen", []))
        found = cost.spent(engine.store.root / "lead", before.get("at", 0), now, skip=seen)
        ids = found.pop("ids")
        if before and found["turns"]:
            engine.store.note("workshop", "lead", "spent", step=STEP, **found)
        engine.store.write(STATE, {"at": now, "seen": sorted(seen | set(ids))})


def figures(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """By the Monday of each week, as the send-backs are. A week with no spend logged has null, as nobody knows what it cost."""
    usd: dict[str, float] = defaultdict(float)
    for e in events:
        if e["type"] == "spent" and e["step"] in (STEP, cost.WORKSTREAM_LEAD):
            usd[_week(spent_at(e))] += e.get("usd") or e.get("usd_capped") or 0
    merged = {week: found["merged"] for week, found in _send_back_figures(events).items()}
    return {
        week: {"merged": merged.get(week, 0), "usd": round(usd[week], 4) if week in usd else None, "per_ticket": round(usd[week] / merged[week], 4) if week in usd and week in merged else None}
        for week in sorted(merged.keys() | usd.keys())
    }


def stats_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    return {"lead_cost_per_merged": figures(events)}


def stats_lines(events: list[dict[str, Any]]) -> list[str]:
    found = figures(events)
    if all(n["usd"] is None for n in found.values()):
        return []
    lines = []
    for week, n in found.items():
        each = "not logged" if n["usd"] is None else f"${n['per_ticket']:.2f}" if n["merged"] else "none merged"
        lines.append(f"  {week}: {each} ({'' if n['usd'] is None else '$%.2f over ' % n['usd']}{n['merged']} merged)")
    return ["Lead cost per merged work item, by week merged:", *lines]
