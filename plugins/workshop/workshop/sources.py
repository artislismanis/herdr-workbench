"""Where work comes from. Each source hands the runner the same Work item."""

import base64
import contextlib
import itertools
import json
import os
import re
import shutil
import sys
import uuid
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol, TypeVar

from . import etags
from .chat import Chat
from .engine_base import PRIORITY, STOPS
from .prs import FAILING
from .guard import Change, check
from .pipeline import RISKS, SECTIONS, SIZES, STAGES, state_root
from .quarantine import label_for, refusal
from .review import fenced
from .shell import ToolError, run, run_json
from .tools import WRITERS, Tools
from .store import stamp


T = TypeVar("T")
COMMAND_LIMIT = 60  # seconds for each call to a command source's script, as a tick reads every repo in turn
SAFE_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")  # what slug() leaves alone, so two ids never share a branch or run folder
FILED: Callable[[str], None] = lambda key: None


@contextlib.contextmanager
def filing(told: Callable[[str], None]) -> Iterator[None]:
    """`told` hears the key of each part's issue before anything links it, as a link can fail."""
    global FILED
    before, FILED = FILED, told
    try:
        yield
    finally:
        FILED = before


@dataclass
class WorkItem:
    key: str
    title: str
    body: str
    url: str = ""
    context: str = ""  # other people's words, as background that never steers the agent
    bug: bool = False  # the tracker marks it one
    design_file: str = ""  # the attached design.md alone, as nothing in the body marks where it ends
    description: str | None = None  # the description field alone, as the body holds comments and attached files too
    requirements_file: str = ""  # the attached requirements.md alone, as the design_file is


@dataclass
class Comment:
    at: float
    mine: bool  # written, and any edit made, by the person running workshop
    who: str
    text: str


@dataclass
class Item:
    key: str
    title: str
    labels: list[str]
    queued: bool  # tagged for delivery
    url: str = ""


# Where a work item has got to. Each source shows these its own way.
SIZE_NAMES = {"S": "small", "M": "medium", "L": "large"}  # what [backlog] calls each size when you rename its label
WORK_ITEM_MOVES = ("queued", "working", "blocked", "review", "approved", "preprod", "merged", "dropped", "done")
CLOSING = ("merged", "done")  # moves that end the work item: a PR in prod, or an analysis run's report posted
ORIGINAL = "Original work item"
MARKER = re.compile(r"\n\n<!-- workshop:(\w+) -->$")  # ends each comment, so a retry can tell it has landed
HEADING = r"(?:## |h2\. )"  # Markdown, or Jira's wiki markup
ORIGINAL_LINE = re.compile(rf"^{HEADING}(?:{ORIGINAL}|Original ticket)[ \t]*$", re.MULTILINE)  # both headings: docs/reference/work-items.md, "Backlog"
PREPARED = re.compile(rf"^({HEADING})({'|'.join(SECTIONS)})[ \t]*$", re.MULTILINE)
JIRA_ROOM = 32000  # Jira refuses a description over 32,767 characters
TABLE_RULE = re.compile(r"\s*\|?(\s*:?-{3,}:?\s*\|)+(\s*:?-{3,}:?\s*)?")


class Source(Protocol):
    def ready(self) -> list[str]: ...
    def get(self, key: str) -> WorkItem: ...
    def claim(self, key: str) -> None: ...
    def report(self, key: str, text: str) -> None: ...
    def finish(self, key: str) -> None: ...
    def guard(self, key: str) -> str: ...
    def move(self, key: str, move: str) -> None: ...
    def comments(self, key: str, since: float) -> list[Comment]: ...
    def backlog(self) -> list[Item]: ...
    def closed(self, key: str) -> bool: ...


class EditableSource(Source, Protocol):
    def body(self, key: str) -> str: ...
    def rewrite(self, key: str, text: str) -> None: ...
    def tag(self, key: str, label: str) -> None: ...
    def untag(self, key: str, label: str) -> None: ...
    def labels(self, key: str) -> list[str]: ...
    def create(self, title: str, body: str, *, labels: Sequence[str] = ()) -> str: ...
    def close(self, key: str, why: str) -> None: ...


def inline(text: str) -> str:
    """Code spans, bold and links. A brace outside code would start a Jira macro, so it's escaped."""
    parts = re.split(r"(`[^`]+`)", text)
    plain = (re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r"[\1|\2]", re.sub(r"\*\*(.+?)\*\*", r"*\1*", re.sub(r"([{}])", r"\\\1", part))) for part in parts[::2])
    return "".join(piece for pair in zip(plain, [f"{{{{{code[1:-1]}}}}}" for code in parts[1::2]] + [""], strict=True) for piece in pair)


def wiki(text: str) -> str:
    """Markdown as Jira's wiki markup, which is what Jira's v2 API reads: there `## ` starts a numbered list, not a heading."""
    lines, out = text.splitlines(), []
    code = fenced(lines)
    for n, line in enumerate(lines):
        if n in code:
            out.append(line if code[n] and code.get(n - 1) else "{code}")  # its first line, or the one that closes it
        elif TABLE_RULE.fullmatch(line):
            continue
        elif line.lstrip().startswith("|"):
            sep = "||" if n + 1 < len(lines) and TABLE_RULE.fullmatch(lines[n + 1]) else "|"
            out.append(sep + sep.join(f" {inline(cell.strip())} " for cell in line.strip().strip("|").split("|")) + sep)
        elif found := re.match(r"(#{1,6}) (.*)", line):
            out.append(f"h{len(found[1])}. {inline(found[2])}")
        elif found := re.match(r"( *)[-*+] (.*)", line):
            out.append("*" * (len(found[1]) // 2 + 1) + " " + inline(found[2]))
        elif found := re.match(r"( *)\d+[.)] (.*)", line):
            out.append("#" * (len(found[1]) // 3 + 1) + " " + inline(found[2]))
        elif re.fullmatch(r"\s*(-{3,}|\*{3,})\s*", line):
            out.append("----")
        else:
            out.append(inline(line))
    return "\n".join(out)


SUMMARY = re.compile(r"^### Summary[ \t]*\n(.*?)(?=^### |\Z)", re.MULTILINE | re.DOTALL)


def summary_of(text: str) -> str:
    """The short map a report opens with, for the work item. An old report has none."""
    found = SUMMARY.search(text)
    return found.group(1).strip() if found else ""


def short_summary(text: str) -> str:
    """A report's summary, up to the next heading of any level."""
    return re.split(r"^#{1,6} ", summary_of(text), flags=re.MULTILINE)[0].strip() or "The report has no summary."


def for_readers(text: str) -> str:
    """An analysis report as people get it: without its verdict line, which is for workshop, or the places it proposed, which you settled at the gate."""
    text = re.sub(r"^## Where this goes[ \t]*\n.*?(?=^#{1,2} |\Z)", "", text, flags=re.MULTILINE | re.DOTALL)
    return re.sub(r"^VERDICT: \w+\s*$", "", text, flags=re.MULTILINE).strip() + "\n"


def jira_open(req: urllib.request.Request, timeout: int) -> bytes:
    """Jira says why it refused, such as a field a move requires, so that goes into the error, not just the status."""
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as refused:
        try:
            said = json.loads(refused.read() or b"{}")
        except ValueError:
            said = {}
        reasons = [*said.get("errorMessages", []), *(f"{field}: {why}" for field, why in said.get("errors", {}).items())]
        raise ToolError(f"Jira refused it ({refused.code}): {' '.join(reasons) or refused.reason}") from refused


def shortened(text: str, room: int, name: str) -> str:
    """As much as fits, cut at a heading so no part ends halfway, then where the rest is."""
    note = f"\n\n_This part is too long for a Jira description. The whole of it is in the attachment {name}._"
    if len(text) + len(note) <= room:
        return text + note
    cut = text[: max(room - len(note), 0)]
    heading = max(cut.rfind("\nh2. "), cut.rfind("\nh3. "), cut.rfind("\nh4. "))
    return (cut[:heading] if heading > 0 else cut).rstrip() + note


def prepared(body: str, section: str, text: str, heading: str = "## ", markup: Callable[[str], str] = str) -> str:
    """A work item with one section written. What's prepared sits on top, so a rerun replaces it and the original stays once.
    markup turns Markdown into the work item's own format: for the new section, and for a section written under the other heading."""
    # GitHub hands back a web edit with CRLF, which would hide the headings and nest the sections.
    parts = ORIGINAL_LINE.split(body.replace("\r\n", "\n"), maxsplit=1)
    top, original = parts if len(parts) == 2 else ("", parts[0])
    parts = PREPARED.split(top)
    sections = {name: (part if mark == heading else markup(part)).strip("\n").rstrip() for mark, name, part in zip(parts[1::3], parts[2::3], parts[3::3], strict=True)} | {section: markup(text).strip()}
    written = [f"{heading}{name}\n\n{sections[name]}" for name in SECTIONS if name in sections]
    return "\n\n".join([*written, f"{heading}{ORIGINAL}\n\n{original.strip()}"]).strip() + ("\n" if not original.strip() else "")


def noted(body: str, origin: str, text: str, heading: str = "## ", markup: Callable[[str], str] = str) -> str:
    """A work item with a note under its own heading for each landing, after all else. A second note from the same landing replaces the first, and the rest stays as it is."""
    title = f"{heading}Since the design: {origin}"
    block = f"{title}\n\n{markup(text).strip()}"
    body = body.replace("\r\n", "\n")
    earlier = re.compile(rf"^{re.escape(title)}[ \t]*\n.*?(?=^{re.escape(heading)}|\Z)", re.MULTILINE | re.DOTALL)
    return earlier.sub(lambda _: f"{block}\n\n", body, count=1) if earlier.search(body) else f"{body.rstrip()}\n\n{block}\n"


def taken_over(body: str, origin: str, what: str) -> str:
    """A work item with the one line another handed it, under a heading for that origin. A second one replaces that line alone, so what a person wrote below it stays."""
    title = f"## Taken over from {origin}"
    body = body.replace("\r\n", "\n")
    earlier = re.compile(rf"^{re.escape(title)}[ \t]*$(?:\n+(?!## )[^\n]+)?", re.MULTILINE)
    block = f"{title}\n\n{what}"
    return earlier.sub(lambda _: block, body, count=1) if earlier.search(body) else f"{body.rstrip()}\n\n{block}\n"


GITHUB_HISTORY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      state createdAt lastEditedAt
      author { login __typename }
      editor { login __typename }
      labels(first: 100) { nodes { name } }
      blockedBy(first: 20) { nodes { number state } }
      comments(last: 100) { nodes {
        createdAt lastEditedAt body
        author { login __typename }
        editor { login __typename }
      } }
      timelineItems(last: 100, itemTypes: [LABELED_EVENT, RENAMED_TITLE_EVENT]) { nodes {
        __typename
        ... on LabeledEvent { createdAt label { name } actor { login __typename } }
        ... on RenamedTitleEvent { createdAt actor { login __typename } }
      } }
    }
  }
}
"""


def _gh_change(at: str | None, who: dict[str, str] | None) -> list[Change]:
    if not at or not who:
        return []
    return [Change(at, who["login"], who["__typename"] != "Bot")]


ISSUE = {"state": str, "labels": [{"name": str}]}  # what `etags.read` keeps of one issue, of a list to queue from and of a list to show
NUMBERS = [{"number": int, "pull_request": dict | etags.ABSENT}]
ISSUES = [NUMBERS[0] | {"title": str, "html_url": str, "labels": [{"name": str}]}]


class GitHubSource:
    """Issues in the repo itself, picked up by label."""

    def __init__(self, repo: Path, label: str) -> None:
        self.repo, self.label = repo, label
        self.guarded: dict[str, list[str]] = {}  # each work item's labels, as guard read them. A closed one is out of the queue, so its delivery label is left out

    def ready(self) -> list[str]:
        """What to look at next. It can come from a saved answer, so `left_queue` or `ready_now` decides."""
        return self._labelled(stored=True)

    def ready_now(self) -> list[str]:
        return self._labelled(stored=False)

    def _labelled(self, *, stored: bool) -> list[str]:
        only = f"&labels={urllib.parse.quote(self.label, safe='')}"
        return sorted((str(i["number"]) for i in self._open(NUMBERS, only, stored=stored)), key=int)

    def _open(self, shape: Any, only: str = "", *, stored: bool, every: bool = False) -> list[dict[str, Any]]:
        """The open issues, the newest 200 at most unless `every` is set. GitHub lists PRs among them, so a page of 100 can hold fewer."""
        found: dict[int, dict[str, Any]] = {}  # by number, as a new issue between two reads moves one onto the next page
        for page in itertools.count(1):
            listed = etags.read(f"repos/{{owner}}/{{repo}}/issues?state=open&per_page=100&page={page}{only}", shape, self.repo, stored=stored)
            found |= {i["number"]: i for i in listed if "pull_request" not in i}
            if len(listed) < 100 or (len(found) >= 200 and not every):
                break
        return list(found.values())[: None if every else 200]

    def _issue(self, key: str) -> dict[str, Any]:
        return etags.read(f"repos/{{owner}}/{{repo}}/issues/{key}", ISSUE, self.repo)

    def closed(self, key: str) -> bool:
        return self._issue(key)["state"] == "closed"

    def backlog(self, *, stored: bool = True, every: bool = False) -> list[Item]:
        items = [Item(str(i["number"]), i["title"], [n["name"] for n in i["labels"]], False, i["html_url"]) for i in self._open(ISSUES, stored=stored, every=every)]
        found = [Item(i.key, i.title, i.labels, self.label in i.labels, i.url) for i in items if every or f"{self.label}-claimed" not in i.labels]
        return sorted(found, key=lambda i: (not i.queued, int(i.key) if i.queued else 0))  # queued ones as `ready` has them

    def body(self, key: str) -> str:
        return run_json("gh", "issue", "view", key, "--json", "body", cwd=self.repo)["body"]

    def rewrite(self, key: str, text: str) -> None:
        run("gh", "issue", "edit", key, "--body", text, cwd=self.repo)

    def retitle(self, key: str, title: str) -> None:
        run("gh", "issue", "edit", key, "--title", title, cwd=self.repo)

    def note(self, key: str, origin: str, text: str) -> None:
        """What a part that merged changed for this work item, under its own heading. The work item's design stays as it was."""
        self.rewrite(key, noted(self.body(key), origin, text))

    def hand_on(self, origin: str, target: str, what: str) -> None:
        """What another issue gave this one, under its own heading, so a later prepare of this issue keeps it. A rerun replaces it."""
        key = target.removeprefix("#")
        if key == origin:
            raise ToolError(f"#{key} can't hand work to itself. Fix that HANDOFF line in the report, then retry")
        if self.closed(key):
            raise ToolError(f"#{key} is closed, so it can't take work. Fix that HANDOFF line in the report or reopen the issue, then retry")
        self.rewrite(key, taken_over(self.body(key), f"#{origin}", what))

    def create(self, title: str, body: str, *, labels: Sequence[str] = ()) -> str:
        for name in labels:
            run("gh", "label", "create", name, "--force", cwd=self.repo)
        return run("gh", "issue", "create", "--title", title, "--body", body, *[arg for name in labels for arg in ("--label", name)], cwd=self.repo).strip().rsplit("/", 1)[-1]

    def add_part(self, original: str, blocker: str, title: str, body: str) -> str:
        """An issue for one more PR of a design, with the original's labels, blocked by the PR before it."""
        labels = [name for name in self.labels(original) if name not in (self.label, f"{self.label}-claimed", label_for(self.label))]
        key = run("gh", "issue", "create", "--title", title, "--body", body, *[arg for name in labels for arg in ("--label", name)], cwd=self.repo).strip().rsplit("/", 1)[-1]
        FILED(key)
        self.link_part(original, blocker, key)
        return key

    def link_part(self, original: str, blocker: str, key: str) -> None:
        if blocker:  # a part that needs none of the others has none
            blocking = run_json("gh", "api", f"repos/{{owner}}/{{repo}}/issues/{blocker}", cwd=self.repo)["id"]
            run("gh", "api", "-X", "POST", f"repos/{{owner}}/{{repo}}/issues/{key}/dependencies/blocked_by", "-F", f"issue_id={blocking}", cwd=self.repo)

    def hand_on_new(self, origin: str, repo: str, title: str, what: str, drop: list[str], labels: Sequence[str] = (), mark: str = "", **_: Any) -> str:
        """An issue for work no work item held yet, with the labels of an origin that is an issue but not the delivery ones, so nothing queues it. Labels that don't exist yet are made."""
        dropped = {name.lower() for name in (self.label, f"{self.label}-claimed", label_for(self.label), *drop)}
        kept = [name for name in (*(self.labels(origin) if origin.isdigit() else ()), *labels) if name.lower() not in dropped]
        for name in dict.fromkeys(kept):
            run("gh", "label", "create", name, "--force", cwd=self.repo)
        body = f"{mark}Taken over from #{origin}.\n\n{what}"
        return run("gh", "issue", "create", "--title", title, "--body", body, *[arg for name in dict.fromkeys(kept) for arg in ("--label", name)], cwd=self.repo).strip().rsplit("/", 1)[-1]

    def close(self, key: str, why: str) -> None:
        run("gh", "issue", "close", key, "--reason", "not planned", "--comment", why, cwd=self.repo)

    def tag(self, key: str, label: str) -> None:
        run("gh", "label", "create", label, "--force", cwd=self.repo)
        run("gh", "issue", "edit", key, "--add-label", label, cwd=self.repo)

    def untag(self, key: str, label: str) -> None:
        run("gh", "issue", "edit", key, "--remove-label", label, cwd=self.repo)

    def labels(self, key: str) -> list[str]:
        return [n["name"] for n in self._issue(key)["labels"]]

    def get(self, key: str, writers_only: bool = False) -> WorkItem:
        i = run_json("gh", "issue", "view", key, "--json", "title,body,url,comments,labels", cwd=self.repo)
        comments = [f"{c['author']['login']}: {c['body']}" for c in i["comments"] if not writers_only or c["authorAssociation"] in WRITERS]
        body = "\n\n".join([i["body"], *comments])
        return WorkItem(key, i["title"], body, i["url"], bug=any(n["name"].lower() == "bug" for n in i.get("labels", [])), description=i["body"])

    def opened_by_writer(self, key: str) -> bool:
        return run_json("gh", "api", f"repos/{{owner}}/{{repo}}/issues/{key}", cwd=self.repo)["author_association"] in WRITERS

    def claim(self, key: str) -> None:
        # The claimed label is what stops the next tick picking it up again.
        claimed = f"{self.label}-claimed"
        run("gh", "label", "create", claimed, "--force", cwd=self.repo)
        # gh refuses to take off a label the repo doesn't have, and a work item started by hand may never have had it.
        removals = [arg for name in self.labels(key) if name.lower() == self.label.lower() for arg in ("--remove-label", name)]
        run("gh", "issue", "edit", key, "--add-label", claimed, *removals, cwd=self.repo)

    def report(self, key: str, text: str) -> None:
        run("gh", "issue", "comment", key, "--body", text, cwd=self.repo)

    def at(self, key: str, move: str) -> bool:
        return f"{self.label}-{move}" in self.labels(key) and (move not in CLOSING or self.closed(key))

    def finish(self, key: str) -> None:
        pass

    def move(self, key: str, move: str) -> None:
        current = run_json("gh", "issue", "view", key, "--json", "labels", cwd=self.repo)["labels"]
        stale = [f"{self.label}-{s}" for s in WORK_ITEM_MOVES if s != move and f"{self.label}-{s}" in [c["name"] for c in current]]
        run("gh", "label", "create", f"{self.label}-{move}", "--force", cwd=self.repo)
        removals = [arg for name in stale for arg in ("--remove-label", name)]
        run("gh", "issue", "edit", key, "--add-label", f"{self.label}-{move}", *removals, cwd=self.repo)
        if move in CLOSING:
            run("gh", "issue", "close", key, cwd=self.repo)

    def comments(self, key: str, since: float) -> list[Comment]:
        issue, me = self._history(key)
        found = []
        for c in issue["comments"]["nodes"]:
            who = (c["author"] or {}).get("login", "")
            mine = who == me and (c["editor"] or {"login": me})["login"] == me
            if (at := stamp(c["createdAt"])) > since:
                found.append(Comment(at, mine, who, c["body"]))
        return found

    def _history(self, key: str) -> tuple[dict[str, Any], str]:
        fields = ["-F", "owner={owner}", "-F", "name={repo}", "-F", f"number={key}"]
        issue = run_json("gh", "api", "graphql", "-f", f"query={GITHUB_HISTORY}", *fields, cwd=self.repo)
        me = etags.read("user", {"login": str}, self.repo)["login"]
        return issue["data"]["repository"]["issue"], me

    def timeline(self, key: str) -> list[dict[str, Any]]:
        """Everything GitHub lists on the issue's page, as a later fix may mention the work item rather than its PR."""
        pages = run_json("gh", "api", f"repos/{{owner}}/{{repo}}/issues/{key}/timeline", "--paginate", "--slurp", cwd=self.repo)
        return [event for page in pages for event in page]

    def label_history(self, key: str) -> list[str]:
        """Every label ever put on the issue or taken off it."""
        return [event["label"]["name"] for event in self.timeline(key) if event.get("event") in ("labeled", "unlabeled")]

    def queued_at(self, key: str) -> float | None:
        """When the work item last got your label, as labelling by hand is also a way into the queue."""
        issue, _ = self._history(key)
        added = [stamp(item["createdAt"]) for item in issue["timelineItems"]["nodes"] if item["__typename"] == "LabeledEvent" and item["label"]["name"] == self.label]
        return max(added, default=None)

    def guard(self, key: str, below: str = "") -> str:
        """Below is the blocker whose open PR the work item starts on top of, so it doesn't hold the work item back."""
        issue, me = self._history(key)
        labels = [n["name"] for n in issue.get("labels", {}).get("nodes", [])]
        if "labels" in issue:
            self.guarded[key] = [name for name in labels if issue.get("state") != "CLOSED" or name.lower() != self.label.lower()]
        if label_for(self.label) in labels:
            return refusal(self.label)
        open_blockers = [str(b["number"]) for b in issue["blockedBy"]["nodes"] if b["state"] == "OPEN" and str(b["number"]) != below]
        if open_blockers:
            return f"blocked by #{', #'.join(open_blockers)}."
        changes = _gh_change(issue["createdAt"], issue["author"]) + _gh_change(issue["lastEditedAt"], issue["editor"])
        for comment in issue["comments"]["nodes"]:
            changes += _gh_change(comment["createdAt"], comment["author"])
            changes += _gh_change(comment["lastEditedAt"], comment["editor"])
        overrides = []
        for item in issue["timelineItems"]["nodes"]:
            if item["__typename"] == "RenamedTitleEvent":
                changes += _gh_change(item["createdAt"], item["actor"])
            elif item["label"]["name"] == f"{self.label}-override" and item["actor"]["login"] == me:
                overrides.append(item["createdAt"])  # someone else's label counts for nothing
        return check(changes, me, overrides)


def jira_moves(moves: dict[str, Any]) -> dict[str, tuple[str, str | None]]:
    """Each move as (status, resolution). A table names the resolution for workflows that require one on the way into the status."""
    found: dict[str, tuple[str, str | None]] = {}
    for name, value in moves.items():
        if isinstance(value, str):
            found[name] = (value, None)
        elif isinstance(value, dict) and set(value) <= {"status", "resolution"} and isinstance(value.get("status"), str) and isinstance(value.get("resolution", ""), str):
            found[name] = (value["status"], value.get("resolution"))
        else:
            raise ValueError(f'[jira.moves] {name} must be a status, or {{ status = "...", resolution = "..." }}')
    return found


class JiraSource:
    """Work items assigned to you, carrying both the label and the repo's name."""

    def __init__(self, repo_name: str, label: str, skip_statuses: list[str], cfg: dict[str, Any]) -> None:
        self.repo_name, self.label, self.skip = repo_name, label, skip_statuses
        self.moves, self.route, self.project = jira_moves(cfg.get("moves", {})), cfg.get("route", []), cfg.get("project", "")
        self.unblocked = cfg.get("unblocked", [])
        self.estimate = cfg.get("estimate", "")  # the name of the field that holds the team's estimate, such as T-Shirt Size
        self.base = cfg["base_url"].rstrip("/")
        self.guarded: dict[str, list[str]] = {}  # each work item's labels, as guard read them
        self.email, self.token = cfg["email"], os.environ.get("JIRA_TOKEN") or cfg["token"]
        pair = f"{self.email}:{self.token}".encode()
        self.auth = "Basic " + base64.b64encode(pair).decode()

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"{self.base}/rest/api/2/{path}", data=data, method=method)
        req.add_header("Authorization", self.auth)
        req.add_header("Content-Type", "application/json")
        raw = jira_open(req, 30)
        return json.loads(raw) if raw else None

    def jql(self, statuses: list[str] | None = None) -> str:
        parts = [
            f'labels = "{self.label}"',
            f'labels = "{self.repo_name}"',
            f'labels != "{self.label}-claimed"',
            "assignee = currentUser()",
            "statusCategory != Done",
        ]
        if statuses is not None:
            names = ", ".join(f'"{s}"' for s in statuses)
            parts.append(f"status in ({names})")
        elif self.skip:
            names = ", ".join(f'"{s}"' for s in self.skip)
            parts.append(f"status not in ({names})")
        return " AND ".join(parts) + " ORDER BY priority DESC, updated ASC"

    def login(self) -> str:
        """Who the token signs in as. Jira answers a search without a login, with nothing found, so only this proves it."""
        if not self.token:
            raise ValueError("no Jira token: set token in [jira], or JIRA_TOKEN")
        try:
            return self._call("GET", "myself")["displayName"]
        except ToolError as refused:
            if isinstance(refused.__cause__, urllib.error.HTTPError) and refused.__cause__.code in (401, 403):
                raise ValueError(f"Jira refused the token for {self.email}") from refused
            raise

    def unknown_resolutions(self) -> list[str]:
        """Resolutions named in [jira.moves] that Jira doesn't have, such as "Won't do" for "Won't Do"."""
        wanted = {r for _, r in self.moves.values() if r}
        return sorted(wanted - {r["name"] for r in self._call("GET", "resolution")}) if wanted else []

    def ready(self) -> list[str]:
        query = urllib.parse.urlencode({"jql": self.jql(), "fields": "key", "maxResults": 100})
        return [i["key"] for i in self._call("GET", f"search/jql?{query}")["issues"]]

    def held(self) -> list[str]:
        """Queued by its label, yet in a skipped status the route puts before the queue, such as Backlog: a label added in Jira skips the move q makes."""
        target = self.moves.get("queued", ("", None))[0]
        early = [s for s in self.skip if target in self.route and s in self.route[: self.route.index(target)]]
        if not early:
            return []
        query = urllib.parse.urlencode({"jql": self.jql(early), "fields": "key", "maxResults": 20})
        return [i["key"] for i in self._call("GET", f"search/jql?{query}")["issues"]]

    def closed(self, key: str) -> bool:
        return self._call("GET", f"issue/{key}?fields=status")["fields"]["status"]["statusCategory"]["key"] == "done"

    def backlog(self, *, every: bool = False) -> list[Item]:
        # The repo's label is the scope, so new work items show before anyone is assigned.
        unclaimed = "" if every else f'labels != "{self.label}-claimed" AND '
        asked = {"jql": f'labels = "{self.repo_name}" AND {unclaimed}statusCategory != Done ORDER BY updated DESC', "fields": "summary,labels,priority", "maxResults": 100}
        page = self._call("GET", f"search/jql?{urllib.parse.urlencode(asked)}")
        issues = page["issues"]
        while every and (token := page.get("nextPageToken")):
            page = self._call("GET", f"search/jql?{urllib.parse.urlencode(asked | {'nextPageToken': token})}")
            issues += page["issues"]
        items = [Item(i["key"], i["fields"]["summary"], i["fields"]["labels"], self.label in i["fields"]["labels"], f"{self.base}/browse/{i['key']}") for i in issues]
        ranks = {i["key"]: int((i["fields"].get("priority") or {}).get("id", sys.maxsize)) for i in issues}
        # Queued ones as `ready` has them. Jira gives its own priorities ids from 1, the highest.
        return sorted((i for i in reversed(items) if i.queued), key=lambda i: ranks[i.key]) + [i for i in items if not i.queued]

    def body(self, key: str) -> str:
        return self._call("GET", f"issue/{key}?fields=description")["fields"].get("description") or ""

    def rewrite(self, key: str, text: str) -> None:
        """Already in wiki markup: publish writes the new section that way, and the rest came from Jira."""
        self._call("PUT", f"issue/{key}", {"fields": {"description": text}})

    def retitle(self, key: str, title: str) -> None:
        self._call("PUT", f"issue/{key}", {"fields": {"summary": title}})

    def _estimate_field(self, key: str) -> tuple[str, list[str]]:
        if not self.estimate:
            return "", []
        found = next((f["id"] for f in self._call("GET", "field") if f["name"] == self.estimate), "")
        if not found:
            raise ValueError(f"Jira has no field named {self.estimate}, the one [jira] estimate names")
        allowed = self._call("GET", f"issue/{key}/editmeta")["fields"].get(found, {}).get("allowedValues", [])
        return found, [a.get("value") or a.get("name", "") for a in allowed]

    def estimate_choices(self, key: str) -> list[str]:
        return self._estimate_field(key)[1]

    def set_estimate(self, key: str, value: str) -> None:
        field, choices = self._estimate_field(key)
        if not field:
            return
        if value not in choices:
            raise ValueError(f"{value!r} isn't a choice for {self.estimate}. Jira offers: {', '.join(choices)}")
        self._call("PUT", f"issue/{key}", {"fields": {field: {"value": value}}})

    def fill_small_estimate(self, key: str) -> None:
        """An empty field gets the first choice named S or Small, and never X-Small. S has no talk to agree an estimate, yet a move can need one."""
        field, choices = self._estimate_field(key)
        if not field or self._call("GET", f"issue/{key}?fields={field}")["fields"].get(field):
            return
        small = next((c for c in choices if re.match(r"s(mall)?\b", c, re.IGNORECASE)), "")
        if not small:
            raise ToolError(f"No choice for {self.estimate} is named S or Small. Jira offers: {', '.join(choices)}.")
        self._call("PUT", f"issue/{key}", {"fields": {field: {"value": small}}})

    def attach(self, key: str, name: str, text: str) -> None:
        boundary = uuid.uuid4().hex
        head = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: text/markdown\r\n\r\n'
        data = head.encode() + text.encode() + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(f"{self.base}/rest/api/2/issue/{key}/attachments", data=data, method="POST")
        req.add_header("Authorization", self.auth)
        req.add_header("X-Atlassian-Token", "no-check")
        req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
        jira_open(req, 60)

    def create(self, title: str, body: str, *, labels: Sequence[str] = ()) -> str:
        if not self.project:
            raise KeyError("[jira] needs project to create work items")
        fields = {"project": {"key": self.project}, "summary": title, "description": wiki(body), "issuetype": {"name": "Task"}, "labels": [self.repo_name, *labels]}
        return self._call("POST", "issue", {"fields": fields})["key"]

    def close(self, key: str, why: str) -> None:
        if "dropped" not in self.moves:
            raise ValueError("[jira.moves] needs a dropped status to close work items")
        self.report(key, why)
        self.move(key, "dropped")

    def tag(self, key: str, label: str) -> None:
        self._call("PUT", f"issue/{key}", {"update": {"labels": [{"add": label}]}})

    def take(self, key: str) -> None:
        """Delivery only picks up work items assigned to you. Someone else's stays theirs."""
        if not self._call("GET", f"issue/{key}?fields=assignee")["fields"]["assignee"]:
            self._call("PUT", f"issue/{key}/assignee", {"accountId": self._call("GET", "myself")["accountId"]})

    def untag(self, key: str, label: str) -> None:
        self._call("PUT", f"issue/{key}", {"update": {"labels": [{"remove": label}]}})

    def labels(self, key: str) -> list[str]:
        return self._call("GET", f"issue/{key}?fields=labels")["fields"]["labels"]

    def get(self, key: str) -> WorkItem:
        f = self._call("GET", f"issue/{key}?fields=summary,description,comment,attachment,issuetype")["fields"]
        comments = [f"{c['author']['displayName']}: {c['body']}" for c in f["comment"]["comments"]]
        attached = self._attached(f.get("attachment") or [])
        body = "\n\n".join([f.get("description") or "", *self._sections(attached), *comments])
        bug = (f.get("issuetype") or {}).get("name", "").lower() == "bug"
        return WorkItem(key, f["summary"], body, f"{self.base}/browse/{key}", bug=bug, design_file=attached.get("design.md", ""), requirements_file=attached.get("requirements.md", ""), description=f.get("description") or "")

    @staticmethod
    def _sections(attached: dict[str, str]) -> list[str]:
        """A section too long for the description is attached in full, and the agent needs all of it. The newest copy of each wins."""
        names = {f"{name.lower()}.md": name for name in SECTIONS}
        return [f"## {names[name]} in full, from {name}\n\n{text}" for name, text in attached.items()]

    def _attached(self, attached: list[dict[str, Any]]) -> dict[str, str]:
        names = {f"{name.lower()}.md" for name in SECTIONS}
        newest = {a["filename"]: a for a in sorted(attached, key=lambda a: a.get("created", "")) if a["filename"] in names}
        found = {}
        for name, item in newest.items():
            req = urllib.request.Request(item["content"])
            req.add_header("Authorization", self.auth)
            found[name] = jira_open(req, 60).decode("utf-8", "replace")
        return found

    def add_part(self, original: str, blocker: str, title: str, body: str) -> str:
        """A work item for one more PR of a design: filed like the original, with its sections attached, and blocked by the PR before it."""
        f = self._call("GET", f"issue/{original}?fields=labels,parent,assignee,priority,issuetype,attachment")["fields"]
        fields: dict[str, Any] = {"project": {"key": original.rsplit("-", 1)[0]}, "summary": title, "description": wiki(body), "issuetype": {"id": f["issuetype"]["id"]}, "labels": [name for name in f["labels"] if name not in (self.label, f"{self.label}-claimed", label_for(self.label))]}
        if f.get("parent"):
            fields["parent"] = {"key": f["parent"]["key"]}
        if f.get("assignee"):
            fields["assignee"] = {"accountId": f["assignee"]["accountId"]}
        if f.get("priority"):
            fields["priority"] = {"id": f["priority"]["id"]}
        key = self._call("POST", "issue", {"fields": fields})["key"]
        FILED(key)
        self.link_part(original, blocker, key, f.get("attachment") or [])
        return key

    def link_part(self, original: str, blocker: str, key: str, attached: list[dict[str, Any]] | None = None) -> None:
        """The original's sections on the part, and its blocker."""
        if attached is None:
            attached = self._call("GET", f"issue/{original}?fields=attachment")["fields"].get("attachment") or []
        for name, text in self._attached(attached).items():
            self.attach(key, name, text)
        # Jira's own wording runs backwards here: the inward issue is the one that blocks.
        if blocker:  # a part that needs none of the others has none
            self._call("POST", "issueLink", {"type": {"name": "Blocks"}, "inwardIssue": {"key": blocker}, "outwardIssue": {"key": key}})

    def hand_on(self, origin: str, target: str, what: str) -> None:
        """What another work item gave this one, under its own heading inside the original, so a later prepare of this work item keeps it. A rerun replaces it."""
        block = f"h2. Taken over from {origin}\n\n{wiki(what)}"
        earlier = re.compile(rf"^h2\. Taken over from {re.escape(origin)}[ \t]*\n.*?(?=^h2\. |\Z)", re.MULTILINE | re.DOTALL)
        body = self.body(target)
        self.rewrite(target, earlier.sub(lambda _: f"{block}\n\n", body, count=1) if earlier.search(body) else f"{body.rstrip()}\n\n{block}")
        self._call("POST", "issueLink", {"type": {"name": "Relates"}, "inwardIssue": {"key": origin}, "outwardIssue": {"key": target}})

    def note(self, key: str, origin: str, text: str) -> None:
        """As GitHub's, in wiki markup."""
        self.rewrite(key, noted(self.body(key), origin, text, "h2. ", wiki))

    def hand_on_new(self, origin: str, repo: str, title: str, what: str, drop: list[str], parent: str | None = None, size: str = "", labels: Sequence[str] = (), mark: str = "") -> str:
        """A work item for work no work item held yet, filed like its origin but not prepared or queued, in the repo named. A parent of none files it with no parent, and a size sets the estimate as it's created, for a project that requires one."""
        f = self._call("GET", f"issue/{origin}?fields=labels,parent,assignee,priority,issuetype")["fields"]
        dropped = (self.label, f"{self.label}-claimed", label_for(self.label), *drop)
        kept = [name for name in f["labels"] if name not in dropped]
        if repo:
            kept = [name for name in kept if name != self.repo_name] + [repo]
        kept += [name for name in labels if name not in (*kept, *dropped)]
        fields: dict[str, Any] = {"project": {"key": origin.rsplit("-", 1)[0]}, "summary": title, "description": wiki(f"{mark}Taken over from {origin}.\n\n{what}"), "issuetype": {"id": f["issuetype"]["id"]}, "labels": kept}
        if f.get("priority"):
            fields["priority"] = {"id": f["priority"]["id"]}
        if parent is None and f.get("parent"):
            fields["parent"] = {"key": f["parent"]["key"]}
        elif parent and parent.lower() != "none":
            fields["parent"] = {"key": parent}
        if size and (self.estimate or size not in SIZES):  # with no estimate field, S, M or L is the label alone
            field, choices = self._estimate_field(origin)
            if not field:
                raise ValueError("A follow-up names a size, and [jira] estimate names no field to hold it")
            if size not in choices:
                raise ValueError(f"{size!r} isn't a choice for {self.estimate}. Jira offers: {', '.join(choices)}")
            fields[field] = {"value": size}
        if f.get("assignee"):
            fields["assignee"] = {"accountId": f["assignee"]["accountId"]}
        key = self._call("POST", "issue", {"fields": fields})["key"]
        self._call("POST", "issueLink", {"type": {"name": "Relates"}, "inwardIssue": {"key": origin}, "outwardIssue": {"key": key}})
        return key

    def upstream(self, key: str) -> list[tuple[str, str]]:
        """What each work item blocking this one agreed, in full, so a handover nobody wrote down still reaches the build."""
        links = self._call("GET", f"issue/{key}?fields=issuelinks")["fields"].get("issuelinks", [])
        found = []
        for blocker in [link["inwardIssue"]["key"] for link in links if link["type"]["inward"] == "is blocked by" and "inwardIssue" in link]:
            attached = self._attached(self._call("GET", f"issue/{blocker}?fields=attachment")["fields"].get("attachment") or [])
            if text := "\n\n".join(attached[f"{name.lower()}.md"] for name in SECTIONS if f"{name.lower()}.md" in attached):
                found.append((blocker, text))
        return found

    def claim(self, key: str) -> None:
        labels = {"update": {"labels": [{"add": f"{self.label}-claimed"}]}}
        self._call("PUT", f"issue/{key}", labels)

    def report(self, key: str, text: str) -> None:
        # Jira's markup can't hide text, so the marker shows as a short line, added after wiki() so nothing escapes it.
        found = MARKER.search(text)
        body = f"{wiki(text[:found.start()])}\n\nref {found[1]}" if found else wiki(text)
        self._call("POST", f"issue/{key}/comment", {"body": body})

    def finish(self, key: str) -> None:
        pass

    def move(self, key: str, move: str) -> None:
        target, resolution = self.moves.get(move, ("", None))
        if not target:
            return
        # Boards often allow only the next column, so a longer move walks the route. Only forwards
        # towards a status on it: a work item never steps along the route to reach one that isn't.
        before = self.route[: self.route.index(target)] if target in self.route else []
        for _ in range(len(self.route) + 1):
            options = self._call("GET", f"issue/{key}/transitions?expand=transitions.fields")["transitions"]
            direct = [t for t in options if target in (t["to"]["name"], t["name"])]
            onward = sorted((t for t in options if t["to"]["name"] in before), key=lambda t: before.index(t["to"]["name"]))
            if not direct and not onward:
                offered = ", ".join(t["to"]["name"] for t in options) or "nothing"
                raise ValueError(f"{key} has no route to {target}: Jira offers {offered}. [jira] route lists the columns to walk.")
            step = (direct or onward[::-1])[0]
            body: dict[str, Any] = {"transition": {"id": step["id"]}}
            # Only a transition that lists the field takes it; Jira answers any other with a 400.
            if direct and resolution and "resolution" in step.get("fields", {}):
                body["fields"] = {"resolution": {"name": resolution}}
            self._call("POST", f"issue/{key}/transitions", body)
            if direct:
                return
        raise ValueError(f"{key} didn't reach {target}")

    def at(self, key: str, move: str) -> bool:
        """Whether the work item has the move already, as Jira offers no transition to the status it's in."""
        target = self.moves.get(move, ("", None))[0]
        return not target or self._call("GET", f"issue/{key}?fields=status")["fields"]["status"]["name"] == target

    def forward(self, key: str, move: str) -> None:
        """A move that only goes forward: a work item already at or past the status on the route, or off it, stays put."""
        target = self.moves.get(move, ("", None))[0]
        if target in self.route:
            status = self._call("GET", f"issue/{key}?fields=status")["fields"]["status"]["name"]
            if status not in self.route[: self.route.index(target)]:
                return
        self.move(key, move)

    def comments(self, key: str, since: float) -> list[Comment]:
        me = self._call("GET", "myself")["accountId"]
        found = []
        for c in self._call("GET", f"issue/{key}?fields=comment")["fields"]["comment"]["comments"]:
            mine = c["author"]["accountId"] == me and c["updateAuthor"]["accountId"] == me
            if (at := stamp(c["created"])) > since:
                found.append(Comment(at, mine, c["author"]["displayName"], c["body"]))
        return found

    def _history(self, key: str) -> list[dict[str, Any]]:
        entries, start = [], 0
        while True:
            page = self._call("GET", f"issue/{key}/changelog?startAt={start}&maxResults=100")
            entries += page["values"]
            start += len(page["values"])
            if page.get("isLast", True) or not page["values"]:
                return entries

    def label_history(self, key: str) -> list[str]:
        """Every label the changelog has on either side of a change."""
        return [name for entry in self._history(key) for item in entry["items"] if item["field"] == "labels" for side in ("fromString", "toString") for name in (item.get(side) or "").split()]

    def queued_at(self, key: str) -> float | None:
        """When the work item last got your label, as labelling by hand is also a way into the queue."""
        added = [
            stamp(entry["created"])
            for entry in self._history(key)
            for item in entry["items"]
            if item["field"] == "labels" and self.label in (item.get("toString") or "").split() and self.label not in (item.get("fromString") or "").split()
        ]
        return max(added, default=None)

    def guard(self, key: str, below: str = "") -> str:
        """Below is the blocker whose open PR the work item starts on top of, so it doesn't hold the work item back."""
        me = self._call("GET", "myself")["accountId"]
        f = self._call("GET", f"issue/{key}?fields=creator,created,comment,issuelinks,labels")["fields"]
        if "labels" in f:
            self.guarded[key] = f["labels"]
        if label_for(self.label) in f.get("labels", []):
            return refusal(self.label)
        blockers = [
            link["inwardIssue"]["key"]
            for link in f.get("issuelinks", [])
            if link["type"]["inward"] == "is blocked by"
            and "inwardIssue" in link
            and link["inwardIssue"]["fields"]["status"]["statusCategory"]["key"] != "done"
            and link["inwardIssue"]["fields"]["status"]["name"] not in self.unblocked
            and link["inwardIssue"]["key"] != below
        ]
        if blockers:
            return f"blocked by {', '.join(blockers)}."

        def person(user: dict[str, str]) -> tuple[str, bool]:
            return user["accountId"], user.get("accountType") != "app"  # automation and apps don't count

        changes = [Change(f["created"], *person(f["creator"]))]
        for comment in f["comment"]["comments"]:
            changes.append(Change(comment["created"], *person(comment["author"])))
            changes.append(Change(comment["updated"], *person(comment["updateAuthor"])))
        overrides = []
        for entry in self._history(key):
            for item in entry["items"]:
                if item["field"] in ("description", "summary"):
                    changes.append(Change(entry["created"], *person(entry["author"])))
                elif item["field"] == "labels" and f"{self.label}-override" in (item.get("toString") or "").split():
                    if entry["author"]["accountId"] == me:  # someone else's label counts for nothing
                        overrides.append(entry["created"])
        return check(changes, me, overrides)


class MarkdownSource:
    """Intent files in a folder. The first heading is the title."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def ready(self) -> list[str]:
        return sorted(p.stem for p in self.folder.glob("*.md"))

    def triage(self) -> list[str]:
        """Proposals waiting in held/ for you to triage. Moving one up into the folder makes it ready."""
        return sorted(p.stem for p in (self.folder / "held").glob("*.md"))

    def closed(self, key: str) -> bool:
        return False  # moving a file out of claimed/ isn't a signal anyone sends

    def has(self, key: str) -> bool:
        """Matched against the files there, as an idea's words can't safely make a path."""
        return any(path.stem == key for pattern in ("*.md", "claimed/*.md", "held/*.md") for path in self.folder.glob(pattern))

    def backlog(self, *, every: bool = False) -> list[Item]:
        ready = [Item(key, self.get(key).title, [], True, str(self.folder / f"{key}.md")) for key in self.ready()]
        claimed = sorted(p.stem for p in (self.folder / "claimed").glob("*.md") if every and not p.name.endswith(".log.md"))  # `report` keeps its log beside the work item
        # Held proposals are listed so a sweep doesn't propose them again, but they aren't queued: nothing will build them until you move them.
        return ready + [Item(key, self.get(key).title, [], False, str(self._file(key))) for key in dict.fromkeys([*self.triage(), *claimed])]

    def _claimed(self, key: str) -> Path:
        return self.folder / "claimed" / f"{key}.md"

    def _file(self, key: str) -> Path:
        for path in (self._claimed(key), self.folder / f"{key}.md", self.folder / "held" / f"{key}.md", self.folder / "done" / f"{key}.md"):
            if path.exists():
                return path
        return self.folder / f"{key}.md"

    def body(self, key: str) -> str:
        return self._file(key).read_text(encoding="utf-8")

    def rewrite(self, key: str, text: str) -> None:
        self._file(key).write_text(text, encoding="utf-8")

    def create(self, title: str, body: str, hold: bool = False, **_: Any) -> str:
        """With hold, the file waits in held/ instead of being ready work."""
        stem = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        if not stem:
            raise ToolError(f"{title!r} has no letters or digits to name a file by")
        key, n = stem, 1
        while self.has(key):  # a title that matches an intent already there must not overwrite it
            n += 1
            key = f"{stem}-{n}"
        where = self.folder / "held" if hold else self.folder
        where.mkdir(exist_ok=True)
        (where / f"{key}.md").write_text(f"# {title}\n\n{body}\n", encoding="utf-8")
        return key

    def hand_on(self, origin: str, target: str, what: str) -> None:
        """As GitHub's, in a file that waits, is claimed or is held."""
        if not self.has(target):
            raise ToolError(f"there's no intent named {target} to hand work to")
        self.rewrite(target, taken_over(self.body(target), origin, what))

    def hand_on_new(self, origin: str, repo: str, title: str, what: str, drop: list[str], mark: str = "", **_: Any) -> str:
        """A proposal in held/, which nothing builds until you move it up."""
        return self.create(title, f"{mark}Taken over from {origin}.\n\n{what}", hold=True)

    def close(self, key: str, why: str) -> None:
        (self.folder / "closed").mkdir(exist_ok=True)
        self._file(key).rename(self.folder / "closed" / f"{key}.md")

    def tag(self, key: str, label: str) -> None:
        pass  # a folder of files has no labels

    def untag(self, key: str, label: str) -> None:
        pass

    def labels(self, key: str) -> list[str]:
        return []

    def get(self, key: str) -> WorkItem:
        body = self.body(key)
        heading = re.search(r"^#\s+(.+)$", body, re.MULTILINE)
        return WorkItem(key, heading[1] if heading else key, body, str(self._file(key)))

    def release(self, key: str) -> None:
        """Move a held proposal up into the folder, which is what makes it ready. An intent of that name already there or claimed stays as it is, and the proposal stays held."""
        if (held := self.folder / "held" / f"{key}.md").exists() and not self.held_beside(key):
            shutil.move(held, self.folder / f"{key}.md")

    def held_beside(self, key: str) -> bool:
        """A held proposal and an intent of the same name, in the folder or claimed, which release won't choose between."""
        return (self.folder / "held" / f"{key}.md").exists() and ((self.folder / f"{key}.md").exists() or self._claimed(key).exists())

    def claim(self, key: str) -> None:
        self.release(key)  # starting a held proposal by its key is you triaging it
        if self._claimed(key).exists() and not (self.folder / f"{key}.md").exists():
            return  # a restart: it was claimed before, and that file is the intent
        self._claimed(key).parent.mkdir(exist_ok=True)
        shutil.move(self.folder / f"{key}.md", self._claimed(key))

    def report(self, key: str, text: str) -> None:
        with (self.folder / "claimed" / f"{key}.log.md").open("a", encoding="utf-8") as log:
            log.write(text + "\n\n")

    def finish(self, key: str) -> None:
        done = self.folder / "done"
        done.mkdir(exist_ok=True)
        shutil.move(self._claimed(key), done / f"{key}.md")

    def move(self, key: str, move: str) -> None:
        pass

    def comments(self, key: str, since: float) -> list[Comment]:
        return []  # no conversation here: use workshop answer

    def guard(self, key: str) -> str:
        return ""  # local files you put there yourself


class CommandSource:
    """Any script you own as a source. It runs as `<command> list`, `claim <id>` and `close <id>`, and `list` prints a JSON array of {id, title, body, labels?}."""

    def __init__(self, repo: str, prefix: str, command: list[str], trusted: bool = False) -> None:
        self.name, self.command, self.trusted = f"{repo} source {prefix}", command, trusted
        self.saved = state_root() / "commands" / repo / prefix  # as listed when claimed, as the script stops listing a claimed item

    def _call(self, *args: str) -> str:
        argv = [str(Path(self.command[0]).expanduser()), *self.command[1:], *args]
        try:
            return run(*argv, timeout=COMMAND_LIMIT)
        except (ToolError, OSError) as failed:
            raise ToolError(f"{self.name}: {failed}") from None

    def _bad(self, why: str) -> ToolError:
        return ToolError(f"{self.name}: list {why}")

    def _listed(self) -> dict[str, dict[str, Any]]:
        try:
            found = json.loads(self._call("list"))
        except ValueError:
            raise self._bad("didn't print JSON") from None
        if not isinstance(found, list):
            raise self._bad("must print an array")
        items: dict[str, dict[str, Any]] = {}
        for n, one in enumerate(found, 1):
            if not isinstance(one, dict) or not all(isinstance(one.get(field), str) for field in ("id", "title", "body")):
                raise self._bad(f"item {n} needs an id, title and body, each text")
            labels = one.get("labels", [])
            if not isinstance(labels, list) or not all(isinstance(label, str) for label in labels):
                raise self._bad(f"item {n}'s labels must be a list of text")
            if not SAFE_ID.fullmatch(one["id"]) or len(one["id"]) > 64:
                raise self._bad(f"item {n}'s id {one['id']!r} must be 1 to 64 lower-case letters and digits, joined by single hyphens")
            if one["id"] in items:
                raise self._bad(f"has the id {one['id']} twice")
            items[one["id"]] = {"title": one["title"], "body": one["body"], "labels": labels}
        return items

    def _item(self, key: str) -> dict[str, Any]:
        """As listed now, or as saved at its claim once the script stops listing it."""
        if not SAFE_ID.fullmatch(key) or len(key) > 64:
            raise ToolError(f"{self.name}: {key!r} isn't an id the script could list")
        if key in (items := self._listed()):
            return items[key]
        try:
            return self._saved(key)
        except FileNotFoundError:
            raise ToolError(f"{self.name}: {key} isn't listed, and was never claimed") from None

    def _saved(self, key: str) -> dict[str, Any]:
        return json.loads((self.saved / f"{key}.json").read_text(encoding="utf-8"))

    def ready(self) -> list[str]:
        return list(self._listed())

    def backlog(self, *, every: bool = False) -> list[Item]:
        listed = self._listed()
        claimed = {p.stem: self._saved(p.stem) for p in sorted(self.saved.glob("*.open")) if every}
        return [Item(key, one["title"], one["labels"], key in listed) for key, one in (claimed | listed).items()]

    def get(self, key: str) -> WorkItem:
        one = self._item(key)
        return WorkItem(key, one["title"], one["body"])

    def body(self, key: str) -> str:
        return str(self._item(key)["body"])

    def labels(self, key: str) -> list[str]:
        return list(self._item(key)["labels"])

    def claim(self, key: str) -> None:
        one = self._item(key)
        self.saved.mkdir(parents=True, exist_ok=True)
        (self.saved / f"{key}.json").write_text(json.dumps(one), encoding="utf-8")
        (self.saved / f"{key}.open").touch()
        self._call("claim", key)

    def close(self, key: str, why: str) -> None:
        self._call("close", key)
        (self.saved / f"{key}.open").unlink(missing_ok=True)

    def move(self, key: str, move: str) -> None:
        if move in CLOSING:  # the fix has landed, or the report is posted, so an upstream item such as a Sentry issue can be resolved
            self.close(key, move)

    def guard(self, key: str, below: str = "") -> str:
        if self.trusted:
            return ""
        return f"{self.name}'s items are other people's words: set trusted = true on its entry to run them, or start one with --over-cap"

    def closed(self, key: str) -> bool:
        return False  # an item the script stops listing after its claim is normal

    def rewrite(self, key: str, text: str) -> None:
        raise ToolError(f"{self.name}: a command source's items can't be edited")

    def create(self, title: str, body: str, **_: Any) -> str:
        raise ToolError(f"{self.name}: a command source can't file work items")

    def report(self, key: str, text: str) -> None:
        pass

    def finish(self, key: str) -> None:
        pass

    def tag(self, key: str, label: str) -> None:
        pass

    def untag(self, key: str, label: str) -> None:
        pass

    def comments(self, key: str, since: float) -> list[Comment]:
        return []


def _who(node: dict[str, Any]) -> str:
    return (node["author"] or {}).get("login", "ghost")


def number_of(key: str) -> str:
    return key.rsplit("-", 1)[-1]


STANDING = """query($owner: String!, $repo: String!, $number: Int!) { repository(owner: $owner, name: $repo) { pullRequest(number: $number) {
  commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
  reviewThreads(first: 30) { nodes { isResolved comments(first: 1) { nodes { author { login } } } } }
} } }"""
# How a review shows as yours: the API path and field. Teams that assign reviewers themselves use none.
CLAIMS = {
    "none": ("", ""),
    "github-reviewer": ("repos/{owner}/{repo}/pulls/%s/requested_reviewers", "reviewers[]"),
    "github-assignee": ("repos/{owner}/{repo}/issues/%s/assignees", "assignees[]"),
    "chat-reaction": ("", ""),  # the claim reaction on the message that asked
}


class PullRequestSource:
    """A PR under review. It only reads, except for the claim you chose: what else reaches GitHub is what you post from hunk."""

    def __init__(self, repo: Path, action: str = "none", chat: Chat | None = None) -> None:
        self.repo, self.action, self.chat = repo, action, chat

    def details(self, key: str) -> dict[str, Any]:
        return run_json("gh", "pr", "view", number_of(key), "--json", "title,body,url,state,isCrossRepository,baseRefName,author", cwd=self.repo)

    def guard(self, key: str) -> str:
        pr = self.details(key)
        if pr["isCrossRepository"]:
            return "it comes from a fork, and forks never run"
        return "" if pr["state"] == "OPEN" else f"it is {pr['state'].lower()}"

    def get(self, key: str) -> WorkItem:
        pr = self.details(key)
        return WorkItem(key, pr["title"], pr["body"], pr["url"])

    def closed(self, key: str) -> bool:
        return self.details(key)["state"] != "OPEN"

    def ready(self) -> list[str]:
        return []

    def backlog(self) -> list[Item]:
        return []

    def comments(self, key: str, since: float) -> list[Comment]:
        return []

    def claim(self, key: str) -> None:
        path, field_name = CLAIMS[self.action]
        if path:
            me = run("gh", "api", "user", "--jq", ".login").strip()
            run("gh", "api", "-X", "POST", path % number_of(key), "-f", f"{field_name}={me}", cwd=self.repo)
        if self.action == "chat-reaction" and self.chat:
            self.chat.react(self.details(key)["url"])

    def decided(self, key: str, since: float) -> str:
        """What your own review said, if you've posted one since then."""
        pr = run_json("gh", "pr", "view", number_of(key), "--json", "reviews", cwd=self.repo)
        me = run("gh", "api", "user", "--jq", ".login").strip()
        mine = [r for r in pr["reviews"] if _who(r) == me and r.get("submittedAt") and stamp(r["submittedAt"]) >= since]
        return mine[-1]["state"] if mine else ""

    def standing(self, key: str) -> dict[str, Any]:
        """What's still wrong with the PR, whoever's review this is."""
        found = run_json("gh", "api", "graphql", "-F", "owner={owner}", "-F", "repo={repo}", "-F", f"number={number_of(key)}", "-f", f"query={STANDING}", cwd=self.repo)
        pr = found["data"]["repository"]["pullRequest"]
        checks = pr["commits"]["nodes"][-1]["commit"]["statusCheckRollup"] or {}
        opened = [t["comments"]["nodes"][0] for t in pr["reviewThreads"]["nodes"] if not t["isResolved"] and t["comments"]["nodes"]]
        return {"failing": checks.get("state") in FAILING, "copilot": sum("copilot" in (c["author"] or {}).get("login", "").lower() for c in opened)}

    def activity(self, key: str, since: float) -> list[str]:
        """What other people did on the PR since then, to flag a review you haven't claimed."""
        pr = run_json("gh", "pr", "view", number_of(key), "--json", "author,reviews,comments", cwd=self.repo)
        people = {run("gh", "api", "user", "--jq", ".login").strip(), _who(pr)}
        done = [(_who(r), r["submittedAt"], f"reviewed: {r['state'].lower().replace('_', ' ')}") for r in pr["reviews"]]
        done += [(_who(c), c["createdAt"], "commented") for c in pr["comments"]]
        return sorted({f"{who} {what}" for who, at, what in done if who not in people and stamp(at) > since})

    def report(self, key: str, text: str) -> None:
        pass

    def finish(self, key: str) -> None:
        pass

    def move(self, key: str, move: str) -> None:
        pass


BOT_CLAIM = " (bot: a claim to check)"
REVIEW_CLAIM = "(second AI review: a claim to check)"
PERMISSIONS: dict[tuple[str, str], bool] = {}  # who can write, by repo path and login. Each command and tick is its own process, so it lasts that long


class ReplySource(PullRequestSource):
    """Your own PR with comments to answer. Replies go out only through Engine.send_replies, on your go."""

    def __init__(self, repo: Path, bots: Sequence[str] = (), found: str = "") -> None:
        super().__init__(repo)
        self.bots, self.found = bots, found

    def conversation(self, key: str) -> dict[str, Any]:
        return Tools().conversation(self.details(key)["url"])

    def trusted(self, node: dict[str, Any]) -> bool:
        """Whether these words may steer a reply: a bot you named, or someone who can write to the repo."""
        author = node["author"] or {}
        login = author.get("login", "ghost")
        if author.get("__typename") == "Bot":  # the type too, as anyone can register a bot's name as a user
            return login in self.bots
        if login == "ghost":
            return False
        if (known := (str(self.repo), login)) not in PERMISSIONS:
            try:
                permission = run("gh", "api", f"repos/{{owner}}/{{repo}}/collaborators/{login}/permission", "--jq", ".permission", cwd=self.repo).strip()
            except ToolError as failed:
                if "is not a user" not in str(failed):
                    raise
                permission = ""
            PERMISSIONS[known] = permission in ("admin", "write")  # maintain reads as write
        return PERMISSIONS[known]

    def said(self, key: str, found: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        """The PR's reviews, comments and open threads, split into the trusted and the rest. A thread is under key, its first comment, and answered with answer, its last."""
        found = self.conversation(key) if found is None else found
        split: list[dict[str, Any]] = [{"reviews": [], "comments": [], "threads": []} for _ in range(2)]
        for kind in ("reviews", "comments"):
            for node in found[kind]["nodes"]:
                if node["body"].strip():
                    split[not self.trusted(node)][kind].append(node)
        for thread in found["reviewThreads"]["nodes"]:
            notes = thread["comments"]["nodes"]
            if thread["isResolved"] or not notes:
                continue
            about = {"key": notes[0]["databaseId"], "answer": notes[-1]["databaseId"], "path": thread["path"], "line": thread["line"]}
            trust = [self.trusted(note) for note in notes]
            for side, wanted in zip(split, (True, False), strict=True):
                if kept := [note for note, ok in zip(notes, trust, strict=True) if ok == wanted]:
                    side["threads"].append(about | {"notes": kept})
        return split[0], split[1]

    def guard(self, key: str) -> str:
        if self.details(key)["author"]["login"] != run("gh", "api", "user", "--jq", ".login", cwd=self.repo).strip():
            return "it isn't your PR"
        return super().guard(key)

    def get(self, key: str) -> WorkItem:
        pr = self.details(key)
        trusted, others = self.said(key)
        says = lambda node: _who(node) + (BOT_CLAIM if (node["author"] or {}).get("__typename") == "Bot" else "")  # noqa: E731
        parts = [pr["body"]]
        if self.found:  # never posted on the PR, so there is no thread to answer. Ahead of what people said, which learn.py reads to the end
            parts += [f"## Findings {REVIEW_CLAIM}", self.found]
        reviews = [f"{says(r)} ({r['state'].lower()}): {r['body']}" for r in trusted["reviews"]]
        comments = [f"{says(c)}: {c['body']}" for c in trusted["comments"]]
        if reviews or comments:
            parts += ["## On the PR, answered with comment null", *reviews, *comments]
        for thread in trusted["threads"]:
            parts += [f"## Thread on {thread['path']}:{thread['line'] or 'outdated'}, answered with comment {thread['answer']}", *(f"{says(n)}: {n['body']}" for n in thread["notes"])]
        context = [f"{_who(n)} on the PR: {n['body']}" for n in [*others["reviews"], *others["comments"]]]
        context += [f"{_who(n)} on {t['path']}:{t['line'] or 'outdated'}: {n['body']}" for t in others["threads"] for n in t["notes"]]
        return WorkItem(key, pr["title"], "\n\n".join(parts), pr["url"], "\n\n".join(context))

    def reply(self, key: str, comment: int | None, text: str) -> None:
        if comment is None:
            run("gh", "pr", "comment", number_of(key), "--body", text, cwd=self.repo)
        else:
            run("gh", "api", "-X", "POST", f"repos/{{owner}}/{{repo}}/pulls/{number_of(key)}/comments/{comment}/replies", "-f", f"body={text}", cwd=self.repo)


class IndependentSource(PullRequestSource):
    """A drafted PR read against the work item that asked for it, and nothing the run that built it wrote."""

    def __init__(self, repo: Path, work_item: Callable[[], WorkItem]) -> None:
        super().__init__(repo)
        self.work_item=work_item

    def get(self, key: str) -> WorkItem:
        return self.work_item()


class CheckSource(IndependentSource):
    """The second check of a commit that may have no PR yet, so nothing here asks GitHub for one."""

    def guard(self, key: str) -> str:
        return ""

    def activity(self, key: str, since: float) -> list[str]:
        return []


class CiSource(ReplySource):
    """Your own PR with failing checks. The agent reads them itself, with whatever the repo's CI uses."""

    def get(self, key: str) -> WorkItem:
        return PullRequestSource.get(self, key)


class PrepareSource:
    """A talk about a work item. It reads the work item, and changes it only through publish and signed, which your go calls."""

    def __init__(self, work_item: EditableSource, labels: dict[str, str]) -> None:
        self.work_item, self.names = work_item, labels

    def _key(self, key: str) -> str:
        return key.removeprefix("prep-")

    def _label(self, stage: str) -> str:
        return self.names.get(stage, stage)

    def _size_label(self, size: str) -> str:
        return self.names.get(SIZE_NAMES[size], f"size-{size.lower()}")

    def _risk_label(self, risk: str) -> str:
        return self.names.get(f"{risk}_risk", f"risk-{risk}")  # plain `medium` is size M's

    def guard(self, key: str) -> str:
        return "the work item is closed." if self.work_item.closed(self._key(key)) else ""

    def get(self, key: str) -> WorkItem:
        return self.work_item.get(self._key(key))

    def closed(self, key: str) -> bool:
        return self.work_item.closed(self._key(key))

    def vetted(self, key: str) -> WorkItem:
        """The work item as a rating reads it. On GitHub, only comments by people with a part in the repo are in it."""
        source, bare = owner(self.work_item, self._key(key))
        return source.get(bare, writers_only=True) if isinstance(source, GitHubSource) else source.get(bare)

    def from_outside(self, key: str) -> bool:
        """Whether someone with no part in the repo opened it, which only GitHub says."""
        source, bare = owner(self.work_item, self._key(key))
        return isinstance(source, GitHubSource) and not source.opened_by_writer(bare)

    def stages(self, key: str) -> list[str]:
        """How far the work item has been signed off, in the plain names pipelines use."""
        found = self.work_item.labels(self._key(key))
        return [stage for stage in STAGES if self._label(stage) in found]

    def size(self, key: str) -> str:
        """The size the work item is labelled, or none where it has no size label or several."""
        return self._one(key, "size")

    def set_size(self, key: str, size: str) -> None:
        self._set(key, size, SIZES, self._size_label)

    def risk(self, key: str) -> str:
        """The risk the work item is labelled, or none, as with size."""
        return self._one(key, "risk")

    def set_risk(self, key: str, risk: str) -> None:
        self._set(key, risk, RISKS, self._risk_label)

    def lacks(self, key: str, size: str = "", risk: str = "") -> str:
        """Why work can't start on the work item, or nothing. A size or risk you chose counts as its label."""
        return self.unrated(self.work_item.labels(self._key(key)), size, risk)

    def unrated(self, labels: Sequence[str], size: str = "", risk: str = "") -> str:
        chosen = {"size": size, "risk": risk}
        wrong = [kind for kind, found in self.held(labels).items() if not chosen[kind] and len(found) != 1]
        return f"needs one size label and one risk label, and has no single {' or '.join(wrong)} label." if wrong else ""

    def rating(self, size: str, risk: str) -> list[str]:
        """The labels for a size and a risk, leaving out one that isn't a choice."""
        return [*([self._size_label(size)] if size in SIZES else []), *([self._risk_label(risk)] if risk in RISKS else [])]

    def held(self, labels: Sequence[str]) -> dict[str, list[str]]:
        """The sizes and the risks these labels name. Case is ignored, as GitHub ignores it."""
        found = {name.lower() for name in labels}
        kinds = (("size", SIZES, self._size_label), ("risk", RISKS, self._risk_label))
        return {kind: [choice for choice in choices if label(choice).lower() in found] for kind, choices, label in kinds}

    def missing(self, labels: Sequence[str]) -> list[str]:
        """The kinds with no label. None where a kind has two, as adding a label can't fix that."""
        held = self.held(labels)
        return [] if any(len(found) > 1 for found in held.values()) else [kind for kind, found in held.items() if not found]

    def once_labelled(self, key: str) -> set[str] | None:
        """Size, risk or both, where such a label was ever put on or taken off. None with no history of labels."""
        source, bare = owner(self.work_item, self._key(key))
        if not (read := getattr(source, "label_history", None)):
            return None
        return {kind for kind, found in self.held(read(bare)).items() if found}

    def _one(self, key: str, kind: str) -> str:
        held = self.held(self.work_item.labels(self._key(key)))[kind]
        return held[0] if len(held) == 1 else ""

    def _set(self, key: str, value: str, choices: tuple[str, ...], label: Callable[[str], str]) -> None:
        work_item = self._key(key)
        others = {label(other).lower() for other in choices if other != value}
        for name in self.work_item.labels(work_item):
            if name.lower() in others:
                self.work_item.untag(work_item, name)
        self.work_item.tag(work_item, label(value))

    def analysis(self, key: str) -> bool:
        """Whether the work item carries the analysis label, which runs the analysis pipeline."""
        return self._label("analysis") in self.work_item.labels(self._key(key))

    def in_queue(self, key: str) -> bool:
        """Whether the work item carries the delivery label."""
        label = getattr(owner(self.work_item, self._key(key))[0], "label", "")
        return bool(label) and label in self.work_item.labels(self._key(key))

    def sign(self, key: str, stage: str) -> None:
        """A stage signed off with nothing to write on the work item."""
        self.work_item.tag(self._key(key), self._label(stage))

    def publish(self, key: str, section: str, text: str, stage: str) -> None:
        source, work_item = owner(self.work_item, self._key(key))
        summary, name = summary_of(text), f"{section.lower()}.md"
        if isinstance(source, JiraSource) and summary:
            # A person reads the map on the work item. The agent that builds reads the attachment in full.
            source.attach(work_item, name, text)
            source.rewrite(work_item, prepared(source.body(work_item), section, f"{summary}\n\nThe full {section.lower()} is in the attachment {name}.", "h2. ", wiki))
        elif summary:
            source.rewrite(work_item, prepared(source.body(work_item), section, f"{summary}\n\n<details>\n<summary>The full {section.lower()}</summary>\n\n{text.strip()}\n\n</details>"))
        elif isinstance(source, JiraSource):
            body = source.body(work_item)
            written = prepared(body, section, text, "h2. ", wiki)
            if len(written) > JIRA_ROOM:
                source.attach(work_item, name, text)
                written = prepared(body, section, shortened(wiki(text), JIRA_ROOM - len(prepared(body, section, "", "h2. ", wiki)), name), "h2. ")
            source.rewrite(work_item, written)
        else:
            source.rewrite(work_item, prepared(source.body(work_item), section, text))
        source.tag(work_item, self._label(stage))

    def signed(self, key: str, text: str) -> None:
        self.work_item.report(self._key(key), text)

    def estimate_choices(self, key: str) -> list[str]:
        source, work_item = owner(self.work_item, self._key(key))
        return source.estimate_choices(work_item) if isinstance(source, JiraSource) else []

    def set_estimate(self, key: str, value: str) -> None:
        source, work_item = owner(self.work_item, self._key(key))
        if isinstance(source, JiraSource):
            source.set_estimate(work_item, value)

    def fill_small_estimate(self, key: str) -> None:
        source, work_item = owner(self.work_item, self._key(key))
        if isinstance(source, JiraSource):
            source.fill_small_estimate(work_item)

    def retitle(self, key: str, title: str) -> None:
        if retitle := getattr(self.work_item, "retitle", None):
            retitle(self._key(key), title)

    def add_part(self, key: str, blocker: str, title: str, body: str) -> str:
        if not (add := getattr(self.work_item, "add_part", None)):
            raise ToolError("this source can't file a work item for each PR")
        return add(self._key(key), self._key(blocker), title, body)

    def link_part(self, key: str, blocker: str, part: str) -> None:
        if link := getattr(self.work_item, "link_part", None):
            link(self._key(key), self._key(blocker), part)

    def hand_on(self, key: str, target: str, what: str) -> None:
        if not (hand_on := getattr(self.work_item, "hand_on", None)):
            raise ToolError("this source can't hand work to another work item")
        hand_on(self._key(key), target, what)

    def names_file(self, key: str, target: str) -> bool:
        """Whether a handover names a file in the work item's own folder, as a file's key has no number to tell it by."""
        source, _ = owner(self.work_item, self._key(key))
        return isinstance(source, MarkdownSource) and source.has(target.removeprefix(f"{self._key(key).partition(':')[0]}:"))

    def hand_on_new(self, key: str, repo: str, title: str, what: str, **fields: Any) -> str:
        if not (hand_on_new := getattr(self.work_item, "hand_on_new", None)):
            raise ToolError("this source can't file a work item for work handed on")
        drop = [*(self._label(stage) for stage in STAGES), *(name for name in (*map(self._size_label, SIZES), *map(self._risk_label, RISKS)) if name not in fields.get("labels", ())), PRIORITY]  # or it spreads to work nobody put first
        return hand_on_new(self._key(key), repo, title, what, drop, **fields)

    def upstream(self, key: str) -> list[tuple[str, str]]:
        return getattr(self.work_item, "upstream", lambda key: [])(self._key(key))

    def queued(self) -> list[str]:
        found = _ready_now(self.work_item)
        # The queue's order is saved from this, so a list with a source missing would lose those work items their places.
        if failed := failures(self.work_item):
            raise ToolError(together(failed))
        return found

    def enqueue(self, key: str) -> None:
        if isinstance(inbox := owner(self.work_item, self._key(key))[0], MarkdownSource):
            if inbox.held_beside(name := owner(self.work_item, self._key(key))[1]):
                raise ToolError(f"{inbox.folder / 'held' / f'{name}.md'} and {inbox.folder / f'{name}.md'} are both there: close or rename one, and nothing was queued")
            inbox.release(name)  # queueing a held proposal is you triaging it, or nothing would build it
        if label := getattr(owner(self.work_item, self._key(key))[0], "label", ""):  # a folder of intent files has no queue to join
            self.work_item.tag(self._key(key), label)
        if take := getattr(self.work_item, "take", None):
            take(self._key(key))
        if move := getattr(self.work_item, "move", None):  # a skipped status, such as Backlog, hides a work item from the timer
            move(self._key(key), "queued")

    def dequeue(self, key: str) -> None:
        if label := getattr(owner(self.work_item, self._key(key))[0], "label", ""):
            for name in self.work_item.labels(self._key(key)):
                if name.lower() == label.lower():
                    try:
                        self.work_item.untag(self._key(key), name)
                    except ToolError as refused:
                        if f"'{name}' not found" not in str(refused):
                            raise

    def ready(self) -> list[str]:
        return []

    def backlog(self) -> list[Item]:
        return []

    def comments(self, key: str, since: float) -> list[Comment]:
        return []

    def claim(self, key: str) -> None:
        pass

    def report(self, key: str, text: str) -> None:
        pass

    def finish(self, key: str) -> None:
        pass

    def move(self, key: str, move: str) -> None:
        # A talk isn't delivery, so the only move is your yes to the design, and only on a board that has the status for it.
        if move == "designed" and (forward := getattr(self.work_item, "forward", None)):
            forward(self._key(key), move)


class SweepSource:
    """A scheduled look at a repo. It has no work item of its own, so its brief is the backlog, and what it proposes goes through act, on your go."""

    def __init__(self, work_items: EditableSource, name: str, declined: list[str], into: str = "", labels: dict[str, str] | None = None) -> None:
        self.work_items, self.name, self.declined, self.into, self.names = work_items, name, declined, into, labels or {}  # into: the prefix of the source a proposal is filed in

    def _all(self, *, stored: bool) -> list[Item]:
        items = _backlog(self.work_items, stored=stored)
        # A sweep that can't see every work item would propose ones you already have.
        if failed := failures(self.work_items):
            raise ToolError(together(failed))
        return items

    def out_of_reach(self, key: str) -> str:
        """Why a work item can't be touched, or nothing."""
        found = next((item for item in self._all(stored=False) if item.key == key), None)
        if found is None:
            return "it's no longer open, or it's claimed"
        if found.queued:
            return "it's queued"
        work_items, bare = owner(self.work_items, key)
        # A comment on a held proposal would go to a log you don't triage from, so it's left for you.
        return "it's held for you to triage" if isinstance(work_items, MarkdownSource) and (work_items.folder / "held" / f"{bare}.md").exists() else ""

    def get(self, key: str) -> WorkItem:
        # Queued work is yours, so a sweep can't reach it, but it's listed so that it isn't proposed again.
        work_items = [f"- {item.key}: {item.title}{' (queued)' if item.queued else ''}" for item in self._all(stored=True)] or ["None."]
        declined = [f"- {title}" for title in self.declined] or ["None."]
        return WorkItem(key, f"{self.name} sweep", "\n".join(["Open work items:", *work_items, "", "Declined before:", *declined]))

    def create(self, title: str, body: str, size: str = "", risk: str = "") -> str:
        labels = PrepareSource(self.work_items, self.names).rating(size, risk)  # filed with it, as a retry after a failed tag would file twice
        text = f"{body}\n\nProposed by workshop's {self.name} sweep."
        if isinstance(self.work_items, MultiSource):
            return self.work_items.create(title, text, into=self.into, hold=True, labels=labels)
        # A proposal in a Markdown inbox waits there for you to triage, as you've said yes to filing it, not to building it.
        return self.work_items.create(title, text, hold=True) if isinstance(self.work_items, MarkdownSource) else self.work_items.create(title, text, labels=labels)

    def close_work_item(self, key: str, why: str) -> None:
        self.work_items.close(key, why)

    def comment(self, key: str, text: str) -> None:
        self.work_items.report(key, text)

    def guard(self, key: str) -> str:
        return ""

    def closed(self, key: str) -> bool:
        return False

    def filed_closed(self, key: str) -> bool:
        """Whether a work item in the tracker is closed. Markdown's `closed` is always False for the sake of runs, so there the file in closed/ says it."""
        work_items, key = owner(self.work_items, key)
        if isinstance(work_items, MarkdownSource):
            return (work_items.folder / "closed" / f"{key}.md").exists() and not work_items.has(key)  # filed again under the same title, it's open
        return work_items.closed(key)

    def ready(self) -> list[str]:
        return []

    def backlog(self) -> list[Item]:
        return []

    def comments(self, key: str, since: float) -> list[Comment]:
        return []

    def claim(self, key: str) -> None:
        pass

    def report(self, key: str, text: str) -> None:
        pass

    def finish(self, key: str) -> None:
        pass

    def move(self, key: str, move: str) -> None:
        pass


# Each kind a repo's `sources` can list, with the prefix its keys get unless the entry names one.
PREFIXES = {"github": "gh", "jira": "jira", "markdown": "md", "command": "cmd"}
RESERVED = {"pr", "reply", "ci", "conflict", "sweep", "prep", "rev"}  # runs that are no work item start their keys with these


def _prefix(entry: dict[str, Any]) -> str:
    return entry.get("prefix") or PREFIXES[entry["provider"]]


def _bad_command(name: str, prefix: str, entry: dict[str, Any]) -> str:
    command = entry.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):
        return f"repos.{name}.sources: {prefix} needs command, a list of text that starts with the script"
    if not Path(command[0]).expanduser().is_absolute():
        return f"repos.{name}.sources: {prefix}'s command must start with a full path, or one from ~"
    if not isinstance(entry.get("trusted", False), bool):
        return f"repos.{name}.sources: {prefix}'s trusted must be true or false"
    return ""


def bad_sources(name: str, repo: dict[str, Any]) -> str:
    """What's wrong with a repo's list of sources, or nothing."""
    into = repo.get("sweep_into")
    if not isinstance(repo.get("needs_labels", True), bool):
        return f"repos.{name}.needs_labels must be true or false"
    if "intents" in repo and not isinstance(repo["intents"], str):  # Path() of a list or number would crash later
        return f"repos.{name}.intents must be a folder path"
    if repo.get("source") == "command":
        return f"repos.{name}: command is a provider in sources, not a source"
    if "sources" not in repo:
        return f"repos.{name}.sweep_into needs sources, as a single source has nowhere to choose" if into is not None else ""
    if "source" in repo:
        return f"repos.{name} takes source or sources, not both"
    entries = repo["sources"]
    if not isinstance(entries, list) or not entries or not all(isinstance(entry, dict) for entry in entries):
        return f"repos.{name}.sources must be a list of tables"
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry.get("provider"), str) or entry["provider"] not in PREFIXES:  # a list or table can't be looked up
            return f"repos.{name}.sources takes provider {', '.join(PREFIXES)}"
        prefix = _prefix(entry)
        # No hyphen, so the first one in a branch's name always ends the prefix and two sources never share a branch.
        if not isinstance(prefix, str) or not re.fullmatch(r"[a-z][a-z0-9]*", prefix) or prefix in RESERVED:
            return f"repos.{name}.sources: prefix {prefix!r} must be lower-case letters and digits, and not {', '.join(sorted(RESERVED))}"
        if prefix in seen:
            return f"repos.{name}.sources has the prefix {prefix} twice, so give one its own prefix"
        seen.add(prefix)
        if not isinstance(entry.get("intents", ""), str):
            return f"repos.{name}.sources: {prefix}'s intents must be a folder path"
        if entry["provider"] == "markdown" and "intents" not in {**repo, **entry}:
            return f"repos.{name}.sources: {prefix} needs intents"
        if entry["provider"] == "command" and (wrong := _bad_command(name, prefix, entry)):
            return wrong
        if not isinstance(entry.get("pipeline", ""), str):
            return f"repos.{name}.sources: {prefix}'s pipeline must be a name"
    if into is not None and into not in seen:
        return f"repos.{name}.sweep_into must be one of the sources' prefixes: {', '.join(sorted(seen))}"
    return ""


def for_key(repo: dict[str, Any], key: str) -> dict[str, Any]:
    """The repo's table as it applies to one work item, with the pipeline its source names, if it names one."""
    prefix = key.partition(":")[0]
    found = next((entry for entry in repo.get("sources", []) if _prefix(entry) == prefix), {})
    return repo | {"pipeline": found["pipeline"]} if "pipeline" in found else repo


def needs_labels(repo: dict[str, Any], key: str = "") -> bool:
    """Whether the work item must have a size and a risk label to start. With no key, it's one not filed yet, which goes to the first source."""
    entries = repo.get("sources", [repo])
    entry = next((one for one in entries if "sources" in repo and _prefix(one) == key.partition(":")[0]), entries[0])
    provider = entry.get("provider", entry.get("source"))
    return provider != "markdown" and repo.get("needs_labels", provider == "github")  # a folder has no labels to set


class MultiSource:
    """Several sources for one repo. A key is <prefix>:<the source's own key>, and each call goes to the source its prefix names."""

    def __init__(self, name: str, repo: dict[str, Any], jira: dict[str, Any]) -> None:
        if wrong := bad_sources(name, repo):
            raise ValueError(wrong)
        self.name, self.jira = name, jira
        shared = {k: v for k, v in repo.items() if k != "sources"}
        # A command and its trusted come from the entry alone, so a repo-level trusted can't opt in every source at once.
        self.tables = {_prefix(entry): shared | entry | {"source": entry["provider"]} | ({"prefix": _prefix(entry), "trusted": entry.get("trusted", False)} if entry["provider"] == "command" else {}) for entry in repo["sources"]}
        self.failed: dict[str, str] = {}  # why each source the last ready, held or backlog couldn't read failed
        self.guarded: dict[str, list[str]] = {}  # each work item's labels, as its source's guard read them

    def child(self, prefix: str) -> EditableSource:
        return make_source(self.name, self.tables[prefix], self.jira)

    def owner(self, key: str) -> tuple[EditableSource, str]:
        """The source a key belongs to, and the key as that source knows it."""
        prefix, colon, bare = key.partition(":")
        if not colon or prefix not in self.tables:
            raise ToolError(f"{key} names none of {self.name}'s sources: {', '.join(self.tables)}")
        return self.child(prefix), bare

    def key(self, prefix: str, bare: str) -> str:
        return f"{prefix}:{bare}"

    def _each(self, read: Callable[[EditableSource], list[T]]) -> list[tuple[str, T]]:
        """What every source has, with its prefix. One that fails is noted in failed, and the others are still read."""
        self.failed, found = {}, []
        for prefix in self.tables:
            try:
                source = self.child(prefix)
                if gone := folder_gone(source):
                    raise ToolError(gone)
                found += [(prefix, one) for one in read(source)]
            except STOPS as failed:
                self.failed[prefix] = str(failed)
        return found

    def ready(self) -> list[str]:
        return [self.key(prefix, bare) for prefix, bare in self._each(lambda source: source.ready())]

    def ready_now(self) -> list[str]:
        return [self.key(prefix, bare) for prefix, bare in self._each(_ready_now)]

    def held(self) -> list[str]:
        return [self.key(prefix, bare) for prefix, bare in self._each(lambda source: source.held() if hasattr(source, "held") else [])]

    def backlog(self, *, stored: bool = True, every: bool = False) -> list[Item]:
        return [Item(self.key(prefix, i.key), i.title, i.labels, i.queued, i.url) for prefix, i in self._each(lambda source: _backlog(source, stored=stored, every=every))]

    def create(self, title: str, body: str, into: str = "", hold: bool = False, **more: Any) -> str:
        """In the source `into` names, or the first one listed. With hold, a Markdown source keeps it from being ready work."""
        prefix = into or next(iter(self.tables))
        child = self.child(prefix)
        return self.key(prefix, child.create(title, body, hold=True) if hold and isinstance(child, MarkdownSource) else child.create(title, body, **more))

    def get(self, key: str) -> WorkItem:
        source, bare = self.owner(key)
        return replace(source.get(bare), key=key)

    def claim(self, key: str) -> None:
        source, bare = self.owner(key)
        source.claim(bare)

    def report(self, key: str, text: str) -> None:
        source, bare = self.owner(key)
        source.report(bare, text)

    def finish(self, key: str) -> None:
        source, bare = self.owner(key)
        source.finish(bare)

    def move(self, key: str, move: str) -> None:
        source, bare = self.owner(key)
        source.move(bare, move)

    def guard(self, key: str, below: str = "") -> str:
        source, bare = self.owner(key)
        if not below:
            reason = source.guard(bare)
        else:
            reason = source.guard(bare, below.removeprefix(f"{key.partition(':')[0]}:"))  # type: ignore[call-arg]  # only work item sources stack
        if bare in (read := getattr(source, "guarded", {})):
            self.guarded[key] = read[bare]
        return reason

    def comments(self, key: str, since: float) -> list[Comment]:
        source, bare = self.owner(key)
        return source.comments(bare, since)

    def closed(self, key: str) -> bool:
        source, bare = self.owner(key)
        return source.closed(bare)

    def body(self, key: str) -> str:
        source, bare = self.owner(key)
        return source.body(bare)

    def rewrite(self, key: str, text: str) -> None:
        source, bare = self.owner(key)
        source.rewrite(bare, text)

    def tag(self, key: str, label: str) -> None:
        source, bare = self.owner(key)
        source.tag(bare, label)

    def untag(self, key: str, label: str) -> None:
        source, bare = self.owner(key)
        source.untag(bare, label)

    def labels(self, key: str) -> list[str]:
        source, bare = self.owner(key)
        return source.labels(bare)

    def close(self, key: str, why: str) -> None:
        source, bare = self.owner(key)
        source.close(bare, why)

    # What only some sources can do. Where the key's source can't, each answers as a caller would for a single source without it.

    def _optional(self, key: str, method: str) -> tuple[Callable[..., Any] | None, str]:
        source, bare = self.owner(key)
        return getattr(source, method, None), bare

    def at(self, key: str, move: str) -> bool:
        ask, bare = self._optional(key, "at")
        return bool(ask and ask(bare, move))

    def queued_at(self, key: str) -> float | None:
        ask, bare = self._optional(key, "queued_at")
        return ask(bare) if ask else None

    def timeline(self, key: str) -> list[dict[str, Any]]:
        ask, bare = self._optional(key, "timeline")
        return ask(bare) if ask else []

    def upstream(self, key: str) -> list[tuple[str, str]]:
        ask, bare = self._optional(key, "upstream")
        prefix = key.partition(":")[0]
        return [(self.key(prefix, blocker), text) for blocker, text in ask(bare)] if ask else []

    def estimate_choices(self, key: str) -> list[str]:
        ask, bare = self._optional(key, "estimate_choices")
        return ask(bare) if ask else []

    def set_estimate(self, key: str, value: str) -> None:
        write, bare = self._optional(key, "set_estimate")
        if write:
            write(bare, value)

    def retitle(self, key: str, title: str) -> None:
        write, bare = self._optional(key, "retitle")
        if write:
            write(bare, title)

    def take(self, key: str) -> None:
        write, bare = self._optional(key, "take")
        if write:
            write(bare)

    def forward(self, key: str, move: str) -> None:
        write, bare = self._optional(key, "forward")
        if write:
            write(bare, move)

    def add_part(self, key: str, blocker: str, title: str, body: str) -> str:
        add, bare = self._optional(key, "add_part")
        if not add:
            raise ToolError("this source can't file a work item for each PR")
        prefix = key.partition(":")[0]
        told = FILED
        with filing(lambda part: told(self.key(prefix, part))):
            return self.key(prefix, add(bare, blocker.removeprefix(f"{prefix}:"), title, body))

    def link_part(self, key: str, blocker: str, part: str) -> None:
        link, bare = self._optional(key, "link_part")
        if link:
            prefix = key.partition(":")[0]
            link(bare, blocker.removeprefix(f"{prefix}:"), part.removeprefix(f"{prefix}:"))

    def hand_on(self, key: str, target: str, what: str) -> None:
        hand_on, bare = self._optional(key, "hand_on")
        if not hand_on:
            raise ToolError("this source can't hand work to another work item")
        hand_on(bare, target.removeprefix(f"{key.partition(':')[0]}:"), what)

    def note(self, key: str, origin: str, text: str) -> None:
        note, bare = self._optional(key, "note")
        if not note:
            raise ToolError("this source can't add a note to a work item")
        note(bare, origin, text)

    def hand_on_new(self, key: str, repo: str, title: str, what: str, drop: list[str], **fields: Any) -> str:
        hand_on_new, bare = self._optional(key, "hand_on_new")
        if not hand_on_new:
            raise ToolError("this source can't file a work item for work handed on")
        return self.key(key.partition(":")[0], hand_on_new(bare, repo, title, what, drop, **fields))


def owner(source: Any, key: str) -> tuple[Any, str]:
    """For code that asks what a source is, not just calls it: the one that holds the key, and the key as it knows it."""
    return source.owner(key) if isinstance(source, MultiSource) else (source, key)


def _ready_now(source: Any) -> list[str]:
    """The ready work items with no saved answer. Only GitHub's list can come from one."""
    return source.ready_now() if isinstance(source, GitHubSource | MultiSource) else source.ready()


def _backlog(source: Any, *, stored: bool, every: bool = False) -> list[Item]:
    """The open work items. Only GitHub's list can come from a saved answer. With `every`, claimed ones and those past the usual cap are in it."""
    saved = {"stored": stored} if isinstance(source, GitHubSource | MultiSource) else {}
    return source.backlog(**saved, **({"every": True} if every else {}))


def left_queue(source: Any, key: str) -> str:
    """Why a work item the list called ready may not start or be rated, by what guard read of it, or nothing. features/github_limit.md"""
    held, labels = owner(source, key)[0], source.guarded.get(key) if isinstance(source, GitHubSource | MultiSource) else None
    if labels is None or not isinstance(held, GitHubSource) or held.label.lower() in (label.lower() for label in labels):
        return ""
    return f"GitHub says it isn't open with the `{held.label}` label."


def takes_labels(source: Any, key: str) -> bool:
    """Whether workshop can label the work item. It can't in a Markdown folder or from a `command` source."""
    return not isinstance(owner(source, key)[0], (MarkdownSource, CommandSource))


def failures(source: Any) -> dict[str, str]:
    """Why each of a repo's several sources that couldn't be read failed, by prefix. A single source raises instead."""
    return source.failed if isinstance(source, MultiSource) else {}


def together(failed: dict[str, str]) -> str:
    return "; ".join(f"{prefix}: {why}" for prefix, why in failed.items())


def folder_gone(source: Any) -> str:
    """A missing intent folder reads as an empty one, so where several sources are listed it's checked for."""
    return f"no folder at {source.folder}" if isinstance(source, MarkdownSource) and not source.folder.is_dir() else ""


def make_source(name: str, repo: dict[str, Any], jira: dict[str, Any]) -> EditableSource:
    if "sources" in repo:
        return MultiSource(name, repo, jira)
    if repo.get("source") == "command" and "prefix" not in repo:  # a listed source's table has its prefix
        raise ValueError(bad_sources(name, repo))
    path = Path(repo["path"]).expanduser()
    label = repo.get("label", "ai")
    match repo["source"]:
        case "github":
            return GitHubSource(path, label)
        case "jira":
            return JiraSource(name, label, repo.get("skip_statuses", []), jira)
        case "markdown":
            return MarkdownSource(Path(repo["intents"]).expanduser())
        case "command":
            return CommandSource(name, repo["prefix"], repo["command"], repo["trusted"])
    raise ValueError(f"{name}: unknown source {repo['source']}")
