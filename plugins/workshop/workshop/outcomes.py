"""What became of a merged PR: whether it was reverted or followed by a fix, from what git and GitHub show. Nothing acts on it here."""

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from .shadow import claims
from .usage import spent_at

DAY = 86400
WINDOW = 14 * DAY  # how long after its merge a revert, a fix or a reopened ticket counts against a PR
EVERY = 6 * 3600  # seconds between looks
STATE = "outcomes.json"  # when it last looked, and the PRs whose ticket it has seen closed
FIX = re.compile(r"\b(fix|fixes|fixed|hotfix|bug|bugfix|regression|revert)\b", re.IGNORECASE)


@dataclass
class Merged:
    """One delivery's merged PR, with the events of the claim that led to it."""

    repo: str
    key: str
    pr: str
    at: float
    event: dict[str, Any]
    attempt: list[dict[str, Any]]
    spent: list[dict[str, Any]] = field(default_factory=list)


def merged_prs(events: list[dict[str, Any]]) -> list[Merged]:
    """Oldest first. From the log, as a ticket restarted under the same key replaces its run file."""
    found = []
    for (repo, key), attempts in claims(events).items():
        for attempt in attempts:
            for e in attempt:
                if e["type"] == "merged":
                    pr = next((other["pr"] for other in reversed(attempt) if other["type"] in ("finished", "step") and other.get("pr")), "")
                    found.append(Merged(repo, key, pr, e.get("merged_at") or spent_at(e), e, attempt))
    return sorted(found, key=lambda m: m.at)


def due(events: list[dict[str, Any]], now: float) -> list[Merged]:
    """The merged PRs still worth a look: a day past the window, so the last look sees all of it."""
    return [m for m in merged_prs(events) if m.pr and now - m.at <= WINDOW + DAY]


def _reverts_it(message: str, owner_repo: str, number: str, merge_commit: str) -> bool:
    subject = message.split("\n", 1)[0]
    if subject.startswith(('Revert "Revert ', "Reapply ")):
        return False  # that puts the change back
    return bool(
        (merge_commit and f"This reverts commit {merge_commit}" in message)
        or re.search(rf"\bReverts {re.escape(owner_repo)}#{number}\b", message, re.IGNORECASE)
        or re.fullmatch(rf'Revert ".*\(#{number}\)"(?: \(#\d+\))?', subject)
    )


def reverts(commits: list[tuple[str, float, str]], owner_repo: str, number: str, merge_commit: str, merged_at: float) -> list[tuple[str, str]]:
    """The base's commits that revert this PR inside the window, oldest first, each with its message. Strict, as a source can lose its trust over one."""
    found = sorted((at, commit, message) for commit, at, message in commits if merged_at <= at <= merged_at + WINDOW and _reverts_it(message, owner_repo, number, merge_commit))
    return [(commit, message) for _, commit, message in found]


def fixes(timeline: list[dict[str, Any]], owner_repo: str, number: str, merge_commit: str, merged_at: float, reverted: list[tuple[str, str]]) -> list[str]:
    """PRs in the same repo, merged inside the window, that mention this one or its ticket and are titled as a fix. A revert counts only as a revert."""
    # The PR a reverting commit came in by, as a squash or a merge commit names it.
    reverting = {n for _, message in reverted for found in re.findall(r"\A[^\n]*\(#(\d+)\)(?=\n|\Z)|\AMerge pull request #(\d+) ", message) for n in found if n}
    found = []
    for item in timeline:
        issue = (item.get("source") or {}).get("issue") or {}
        pr = issue.get("pull_request") or {}
        url, at, title = pr.get("html_url") or "", pr.get("merged_at"), issue.get("title") or ""
        other = re.fullmatch(rf"https://[^/]+/{re.escape(owner_repo)}/pull/(\d+)", url, re.IGNORECASE)
        if item.get("event") != "cross-referenced" or not other or not at or other[1] == number or other[1] in reverting:
            continue
        if merged_at < datetime.fromisoformat(at).timestamp() <= merged_at + WINDOW and FIX.search(title) and not _reverts_it(f"{title}\n\n{issue.get('body') or ''}", owner_repo, number, merge_commit):
            found.append(url)
    return found
