"""Open work items by how far they've been prepared. Polling costs no tokens, and the board only reads what this saves."""

import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .chat import CHAT
from .engine_base import PRIORITY, STOPS
from .prs import fetch, review_base
from .shell import ToolError, run
from .sources import EditableSource, Item, PrepareSource, failures, make_source, needs_labels, takes_labels, together
from .store import SNAPSHOT, Store
from .tools import Tools

COLUMNS = ("new", "planned", "designed", "queued")


def column(item: Item, labels: dict[str, str]) -> str:
    if item.queued:
        return "queued"
    if labels.get("designed", "designed") in item.labels:
        return "designed"
    return "planned" if labels.get("planned", "planned") in item.labels else "new"


def rated(source: EditableSource, labels: dict[str, str], item: Item) -> dict[str, str]:
    """The size and the risk its labels name, each only where there's one."""
    return {kind: found[0] for kind, found in PrepareSource(source, labels).held(item.labels).items() if len(found) == 1}


def asked_in_chat(store: Store) -> dict[str, float]:
    return {url: float(found["ts"]) for url, found in store.read(CHAT).get("found", {}).items() if not found.get("taken")}


def waiting_since(items: list[dict[str, Any]], before: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
    """When each PR became yours to move. GitHub's updated time moves with any comment, yours included, so it can't say how long something has waited."""
    earlier = {pr["url"]: pr.get("since", "") for pr in before if pr.get("move") == "you"}
    stamp = datetime.fromtimestamp(now, UTC).isoformat()
    return [{**pr, "since": earlier.get(pr["url"]) or stamp} if pr.get("move") == "you" else pr for pr in items]


def github_repo(path: Path) -> str:
    """owner/name from the checkout's origin, or nothing without one."""
    try:
        return slug_of(run("git", "remote", "get-url", "origin", cwd=path)) if path.is_dir() else ""
    except ToolError:
        return ""


def slug_of(url: str) -> str:
    return "/".join(re.split("[:/]", url.strip().removesuffix(".git"))[-2:])


def pr_scope(cfg: dict[str, Any]) -> str:
    """Workshop only reviews PRs in repos it's set up for, so by default the PR lists hold just those. [prs] search replaces that."""
    return cfg.get("prs", {}).get("search", "") or repo_scope(cfg)


def repo_scope(cfg: dict[str, Any]) -> str:
    return " ".join(sorted({f"repo:{found}" for repo in cfg["repos"].values() if repo.get("path") and (found := github_repo(Path(repo["path"]).expanduser()))}))


def ready_to_merge(prs: list[dict[str, Any]], tools: Tools) -> list[dict[str, Any]]:
    """Makes your green PR that nobody was asked to review yours to merge, where its base asks for no approval. Where GitHub doesn't say, it stays with them."""
    for pr in prs:
        if not (pr.get("mine") and pr["state"] == "awaiting review" and pr["checks"] == "SUCCESS" and not pr["waiting_on"] and not pr["decision"]):
            continue
        try:
            base = review_base(tools, pr["url"], pr["base"], bool(tools.open_below(pr["url"])))
            if not tools.review_asked(pr["url"], base):
                pr["move"], pr["state"] = "you", "ready to merge"
        except STOPS as failed:
            print(f"reading whether {pr['url']} needs an approval: {failed}")
    return prs


def poll(cfg: dict[str, Any], store: Store, clock: Callable[[], float] = time.time) -> dict[str, Any]:
    """One repo failing keeps its last good list, so the board shows it stale, not empty."""
    previous = store.read(SNAPSHOT)
    before = previous.get("repos", {})
    labels = cfg.get("backlog", {})
    repos: dict[str, Any] = {}
    for name, repo in cfg["repos"].items():
        try:
            source = make_source(name, repo, cfg.get("jira", {}))
            found = [{"key": i.key, "title": i.title, "url": i.url, "column": column(i, labels)} | ({"priority": True} if PRIORITY in i.labels else {}) | ({"unrated": True} if i.queued and needs_labels(repo, i.key) and PrepareSource(source, labels).missing(i.labels) and takes_labels(source, i.key) else {}) | rated(source, labels, i) for i in source.backlog()]
            failed = failures(source)  # of a repo's several sources, each that couldn't be read keeps its last good list
            found += [item for item in before.get(name, {}).get("items", []) if item["key"].partition(":")[0] in failed]
            repos[name] = {"polled_at": clock(), "error": together(failed), "items": found}
        except STOPS as failed:
            repos[name] = {"polled_at": 0.0, "items": [], **before.get(name, {}), "error": str(failed)}
    try:
        prs = {"polled_at": clock(), "error": "", "items": waiting_since(ready_to_merge(fetch(pr_scope(cfg), clock(), asked_in_chat(store), cfg.get("prs", {}).get("intake") == "chat"), Tools()), previous.get("prs", {}).get("items", []), clock())}
    except STOPS as failed:
        prs = {"polled_at": 0.0, "items": [], **previous.get("prs", {}), "error": str(failed)}
    snapshot = {"repos": repos, "prs": prs}
    store.write(SNAPSHOT, snapshot)
    return snapshot
