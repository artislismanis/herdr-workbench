"""Open PRs by whose move it is. One GraphQL call a list, run side by side, and the board only reads what this saves."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

from .shell import run_json
from .store import stamp

RECENT_DAYS = 7
BY_ID = 100  # the most GitHub takes in one `nodes`
SAID_MOST = 1500  # threads, so a poll stays under half its old points: features/github_limit.md
COMMENTS = 10  # GitHub prices a query by what it could return, so these sizes are what one poll costs from the hourly limit
FAILING = ("FAILURE", "ERROR")
FIELDS = """
fragment pr on PullRequest {
  number title url isDraft updatedAt state reviewDecision baseRefName
  author { login }
  repository { name }
  commits(last: 1) { nodes { commit { oid statusCheckRollup { state } } } }
  # bodyText is the comment as GitHub shows it, without the markdown and HTML that bots write.
  reviews(last: 20) { nodes { state body: bodyText createdAt author { login __typename } commit { oid } } }
  reviewRequests(first: 20) { nodes { requestedReviewer { ... on User { login } ... on Team { name } } } }
  reviewThreads(first: 30) { nodes { id isResolved path line } }  # what was said comes after, by id: with_said
  comments(last: 10) { nodes { body: bodyText createdAt author { login } } }
}
"""


def searches(scope: str, now: float) -> dict[str, tuple[str, int]]:
    since = (datetime.fromtimestamp(now, UTC) - timedelta(days=RECENT_DAYS)).strftime("%Y-%m-%d")
    merged = f"is:pr is:merged merged:>={since} sort:updated-desc {scope}"
    return {
        "mine": (f"is:open is:pr author:@me {scope}", 25),
        "requested": (f"is:open is:pr review-requested:@me {scope}", 25),
        "reviewed": (f"is:open is:pr reviewed-by:@me -author:@me {scope}", 25),
        "merged_mine": (f"{merged} author:@me", 25),
        "merged_reviewed": (f"{merged} reviewed-by:@me -author:@me", 25),
    }


def latest_reviews(pr: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each person's standing review. As on GitHub, a later comment doesn't clear an approval or a block. Bots advise, and dismissed or unsent reviews don't count. Nor does the author's own, which GitHub records for each reply to a thread."""
    found: dict[str, dict[str, Any]] = {}
    author = (pr["author"] or {}).get("login", "")
    for review in pr["reviews"]["nodes"]:
        if not review["author"] or review["author"]["__typename"] == "Bot" or review["state"] in ("PENDING", "DISMISSED") or review["author"]["login"] == author:
            continue
        who = review["author"]["login"]
        if review["state"] != "COMMENTED" or found.get(who, review)["state"] == "COMMENTED":
            found[who] = review
    return found


def waiting_on(pr: dict[str, Any]) -> list[str]:
    asked = [n["requestedReviewer"] or {} for n in pr["reviewRequests"]["nodes"]]
    return [person.get("login") or person.get("name", "") for person in asked]


def note(node: dict[str, Any]) -> dict[str, str]:
    return {"who": (node["author"] or {}).get("login", "ghost"), "text": node["body"]}  # an account can be deleted


def threads_of(pr: dict[str, Any]) -> list[dict[str, Any]]:
    found = [{"path": t["path"], "line": t["line"], "resolved": t["isResolved"], "said": [note(c) for c in t["comments"]["nodes"]]} for t in pr["reviewThreads"]["nodes"]]
    return sorted(found, key=lambda t: t["resolved"])


def comments_of(pr: dict[str, Any]) -> list[dict[str, str]]:
    """The conversation on the PR itself: its comments and what reviews said overall, newest last."""
    spoken = [n for n in pr["comments"]["nodes"] + pr["reviews"]["nodes"] if n["body"].strip()]
    return [note(n) for n in sorted(spoken, key=lambda n: n["createdAt"])[-COMMENTS:]]


def reviewed_commit(review: dict[str, Any]) -> str:
    return (review["commit"] or {}).get("oid", "")  # a force-push can lose the commit


def my_move(pr: dict[str, Any], reviews: dict[str, dict[str, Any]], head: str, failing: bool, threads: int) -> tuple[str, str]:
    asked = {who: r for who, r in reviews.items() if r["state"] == "CHANGES_REQUESTED"}
    if pr["isDraft"]:
        return "you", "draft"
    if failing:
        return "you", "checks failing"
    if asked:
        if all(reviewed_commit(r) == head for r in asked.values()):
            return "you", "changes requested"
        return ("others", "re-review requested") if set(asked) & set(waiting_on(pr)) else ("you", "re-review")
    if threads:
        return "you", "comments to address"
    if any(r["state"] == "APPROVED" for r in reviews.values()):
        return "you", "approved"
    # A comment in the review summary leaves no thread. A push since then is the answer to it.
    if any(r["state"] == "COMMENTED" and reviewed_commit(r) == head for r in reviews.values()):
        return "you", "comments to address"
    return "others", "awaiting review"


def review_base(tools: Any, url: str, base: str, stacked: bool) -> str:
    """The branch whose rules say what reviews a merge of the PR needs. A stack is judged by the branch under it."""
    return tools.stack_base(url) if stacked else base


def their_move(pr: dict[str, Any], reviews: dict[str, dict[str, Any]], head: str, me: str, requested: bool) -> tuple[str, str]:
    mine = reviews.get(me)
    if pr["isDraft"]:
        return "others", "draft"
    if requested:
        # A push dismisses an approval, and a dismissed review is still one you gave.
        before = mine or any((r["author"] or {}).get("login") == me for r in pr["reviews"]["nodes"])
        return "you", "re-review" if before else "needs review"
    if mine is None:
        return "others", "open"
    if mine["state"] == "APPROVED":
        return "others", "you approved"
    # Without a new request a push may still be work in progress, so it stays with them.
    return "others", "new commits" if reviewed_commit(mine) != head else "waiting for fixes"


def classify(pr: dict[str, Any], me: str, requested: bool = False, merged: bool = False) -> dict[str, Any]:
    commit = pr["commits"]["nodes"][-1]["commit"]
    head, checks = commit["oid"], (commit["statusCheckRollup"] or {}).get("state", "")
    reviews = latest_reviews(pr)
    threads = sum(not t["isResolved"] for t in pr["reviewThreads"]["nodes"])
    author = (pr["author"] or {}).get("login", "")
    mine = author == me
    if merged:
        move, state = "done", "merged"
    elif mine:
        move, state = my_move(pr, reviews, head, checks in FAILING, threads)
    else:
        move, state = their_move(pr, reviews, head, me, requested)
    # Someone else got there before you did: the sign to drop a silent review, or make it a second opinion.
    beaten = sorted(who for who in reviews if who not in (me, author)) if state == "needs review" else []
    return {
        "repo": pr["repository"]["name"],
        "number": pr["number"],
        "title": pr["title"],
        "url": pr["url"],
        "head": head,
        "author": author,
        "me": me,
        "mine": mine,
        "move": move,
        "state": state,
        "checks": checks,
        "threads": threads,
        "reviews": {who: r["state"] for who, r in reviews.items()},
        "waiting_on": waiting_on(pr),
        "decision": pr.get("reviewDecision") or "",
        "base": pr.get("baseRefName", ""),
        "beaten": beaten,
        "discussion": threads_of(pr),
        "comments": comments_of(pr),
        "updated": pr["updatedAt"],
    }


def ask_stands(pr: dict[str, Any], me: str, asked_at: float) -> bool:
    """An ask in chat is answered by your review, or by anyone's approval since, as "could someone review" needs only one. A newer ask starts it again."""
    since = {who: r for who, r in latest_reviews(pr).items() if stamp(r["createdAt"]) >= asked_at}
    return me not in since and not any(r["state"] == "APPROVED" for r in since.values())


def ask(body: str, fragment: str = "", **how: Any) -> Any:
    return run_json("gh", "api", "graphql", "-f", f"query=query {{ rateLimit {{ cost }} {body}}}\n{fragment}", **how)["data"]


def with_said(prs: list[dict[str, Any]]) -> None:
    """Puts its first comments on each thread. Asked inside the lists, GitHub prices 30 threads on every PR, whether or not they're there."""
    threads: dict[str, list[dict[str, Any]]] = {}
    for pr in prs:
        for thread in pr["reviewThreads"]["nodes"]:
            if "comments" not in thread:
                thread["comments"] = {"nodes": []}
                threads.setdefault(thread["id"], []).append(thread)
    ids = list(threads)[:SAID_MOST]
    for at in range(0, len(ids), BY_ID):
        said = ask(f"nodes(ids: {json.dumps(ids[at:at + BY_ID])}) {{ ... on PullRequestReviewThread {{ id comments(first: 3) {{ nodes {{ body: bodyText author {{ login }} }} }} }} }}\n")
        for node in filter(None, said["nodes"]):
            for thread in threads[node["id"]]:
                thread["comments"] = node["comments"]


def fetch(scope: str, now: float, asked: dict[str, float] | None = None, chat_only: bool = False) -> list[dict[str, Any]]:
    """Asked is PRs someone asked you about elsewhere, which GitHub can't search for, and when. Chat_only is for teams where a GitHub request says nothing, as CODEOWNERS adds everyone."""
    asked = asked or {}
    parts = searches(scope, now)
    bodies = [f"{alias}: search(query: {json.dumps(query)}, type: ISSUE, first: {size}) {{ nodes {{ ...pr }} }}\n" for alias, (query, size) in parts.items()]
    bodies += ["".join(f"asked{n}: resource(url: {json.dumps(url)}) {{ ...pr }}\n" for n, url in enumerate(asked))] if asked else []
    # GitHub gives up on a query after 10 seconds with a 502, and all the lists in one query take about that long.
    with ThreadPoolExecutor(len(bodies)) as pool:
        replies = pool.map(lambda body: ask(f"viewer {{ login }}\n{body}", FIELDS), bodies)
    data = {key: value for reply in replies for key, value in reply.items()}
    shown = {alias: data[alias]["nodes"] for alias in parts} | {"asked": [pr for n in range(len(asked)) if (pr := data[f"asked{n}"])]}
    with_said([pr for alias in sorted(shown, key=lambda alias: alias.startswith("merged")) for pr in shown[alias]])
    me = data["viewer"]["login"]
    requested = set() if chat_only else {pr["url"] for pr in data["requested"]["nodes"]}
    found: dict[str, dict[str, Any]] = {}
    for alias in parts:
        merged = alias.startswith("merged")
        for pr in data[alias]["nodes"]:
            found[pr["url"]] = classify(pr, me, pr["url"] in requested, merged)
    for n, url in enumerate(asked):
        pr = data[f"asked{n}"]
        if pr and pr["state"] == "OPEN":
            found[pr["url"]] = classify(pr, me, pr["url"] in requested or ask_stands(pr, me, asked[url])) | {"chat": True}
    return sorted(found.values(), key=lambda pr: pr["updated"], reverse=True)
