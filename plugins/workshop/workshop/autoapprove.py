"""Which sources have earned an automatic approval, from the log. You switch one on per repo with `auto_approve`, and workshop then marks its `S-low` drafts ready when the shadow verdict passes."""

from typing import Any

from .pipeline import SHIPPED
from .shadow import LEAST_PAST
from .stats import shadow_verdicts
from .store import Store
from .usage import spent_at

LEAST_JUDGED = 20  # judged handovers, a guess
DAYS = 60  # or this long in shadow, with as many judged as a percentile needs
MATCHED = 95  # percent of judged handovers with no false approval


def _sources(repo: dict[str, Any]) -> list[str]:
    """Your work items, workshop's sweeps and the repo's own."""
    shipped = (file.stem.removeprefix("sweep-") for file in sorted(SHIPPED.glob("sweep-*.toml")))
    return list(dict.fromkeys(["ticket", *shipped, *repo.get("sweeps", {})]))


def bad(name: str, repo: dict[str, Any]) -> str:
    named = repo.get("auto_approve", [])
    if isinstance(named, list) and all(source in _sources(repo) for source in named):
        return ""
    return f"repos.{name}.auto_approve must be a list of sources, each one of {', '.join(_sources(repo))}"


def on(name: str, repo: dict[str, Any]) -> list[str]:
    """The sources switched on. A value that's wrong switches none on."""
    return [] if bad(name, repo) else repo.get("auto_approve", [])


def _record(events: list[dict[str, Any]], repo: str, source: str) -> tuple[list[dict[str, Any]], list[str], int]:
    """The events of the source since your last reset, the outcome of each judged handover, and where the reset is."""
    sources = {e["key"]: e["source"] for e in events if e["type"] == "shadow" and e["repo"] == repo}
    ours = {key for key, found in sources.items() if found == source}
    cut = max((n for n, e in enumerate(events) if e["type"] == "auto_reset" and e["repo"] == repo and e["source"] == source), default=-1)
    record = [e for e in events[cut + 1 :] if e["repo"] == repo and e["key"] in ours]
    kept = {id(e) for e in record}
    found = [outcome for _, _, e, outcome in shadow_verdicts(events) if id(e) in kept and e["step"] == "handover" and outcome != "restacked"]
    return record, found, cut


def eligibility(events: list[dict[str, Any]], repo: str, source: str, now: float) -> tuple[int, int, list[str]]:
    """Handovers matched and judged, as `stats` counts them, and every reason the source isn't eligible. The record starts at its first shadow event, or at your last reset. A missed saving costs you time and never safety, so it doesn't count against the source."""
    record, found, cut = _record(events, repo, source)
    matched, judged = found.count("matched"), len(found)
    first = next((e for e in events if e["type"] == "shadow" and e["repo"] == repo and e["source"] == source), None)
    since = max(spent_at(first), spent_at(events[cut]) if cut >= 0 else 0) if first else now
    why = []
    if judged < LEAST_JUDGED and not (now - since >= DAYS * 86400 and judged >= LEAST_PAST):
        why.append(f"{judged} judged, and it takes {LEAST_JUDGED}, or {LEAST_PAST} over {DAYS} days")
    if found.count("false") * 100 > (100 - MATCHED) * judged:
        why.append(f"under {MATCHED}% free of false approvals")
    if reverted := sorted({e["key"] for e in record if e["type"] == "reverted"}):
        why.append(f"reverted: {', '.join(reverted)}")
    if rejected := sorted({e["key"] for e in record if e["type"] == "intervened" and e["what"] == "reject"}):
        why.append(f"you said no at a gate: {', '.join(rejected)}")
    return matched, judged, why


def lines(events: list[dict[str, Any]], cfg: dict[str, Any], now: float) -> list[str]:
    """What `stats` adds for the sources switched on, and nothing with none."""
    found = []
    for name, repo in cfg.get("repos", {}).items():
        for source in on(name, repo):
            matched, judged, why = eligibility(events, name, source, now)
            said = f"not eligible ({'; '.join(why)})" if why else "eligible"
            missed = _record(events, name, source)[1].count("missed")
            found.append(f"  {name}/{source}: {matched} matched of {judged} judged, {said}, {missed} missed savings")
    return ["Auto-approve eligibility, for S-low drafts that workshop marks ready:", *found] if found else []


def reset(store: Store, cfg: dict[str, Any], name: str, source: str) -> str:
    """Yours alone, and agents are denied it: what counted against the source, a revert included, counts no more."""
    repo = cfg["repos"].get(name)
    if repo is None or source not in _sources(repo):
        raise KeyError(f"no source {source} in repo {name}: give a repo in your config, and one of {', '.join(_sources(repo or {}))}")
    store.note(name, "auto_approve", "auto_reset", source=source)
    return f"{name}/{source} starts its auto-approve record again from now."
