"""Shared by the tests split out of test_engine.py: fakes and helpers, never tests of their own."""

import json
import os
import re
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine import CI_SETTLE, Engine  # noqa: E402
from workshop.features import plan_check  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop import shell, suite, transcripts  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

Unanswered = getattr(shell, "Unanswered", ToolError)  # the base has no such class: a plain tool failure stands in
from workshop.sources import MARKER, WorkItem  # noqa: E402
from workshop.store import Run, Store  # noqa: E402
from workshop.tools import Conflict, Shadowed, Tools  # noqa: E402


def tokens(build="", read="", lead="", text=""):
    """A config that names a file for each token given, and its path."""
    folder = Path(tempfile.mkdtemp())
    lines = [text, "[github]"]
    for key, token in (("agent_token_file", build), ("read_only_token_file", read), ("lead_token_file", lead)):
        if token:
            (folder / key).write_text(f"{token}\n", encoding="utf-8")
            lines.append(f'{key} = "{folder / key}"')
    (folder / "config.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(folder / "config.toml")


class FakeSource:
    def __init__(self):
        self.claimed, self.reports, self.finished, self.moves, self.said = [], [], [], [], []
        self.is_closed = False
        self.closed_asked, self.closed_fails = 0, False
        self.guard_reason = ""
        self.sent = []  # each comment as sent, marker included
        self.move_fails = self.report_fails = False

    def get(self, key):
        return WorkItem(key, "Title", "Body")

    def labels(self, key):
        return []

    def claim(self, key):
        self.claimed.append(key)

    def report(self, key, text):
        if self.report_fails:
            raise ToolError("no answer")
        self.sent.append(text)
        self.reports.append(MARKER.sub("", text))

    def finish(self, key):
        self.finished.append(key)

    def guard(self, key, below=""):
        self.guarded_below = below
        return self.guard_reason

    def move(self, key, stage):
        if self.move_fails:
            raise ToolError("no answer")
        self.moves.append(stage)

    def comments(self, key, since):
        return self.said

    def closed(self, key):
        self.closed_asked += 1
        if self.closed_fails:
            raise ToolError("no answer")
        return self.is_closed

class FakeWorkItems(FakeSource):
    """A work item that can be read and written, as Prepare needs."""

    def __init__(self):
        super().__init__()
        self.text, self.tags, self.labelled = "Body", [], []
        self.label, self.queue = "", []
        self.reads_text = False  # get() returns text, as a work item that was signed off does

    def ready(self):
        return self.queue

    def get(self, key):
        return WorkItem(key, "Title", self.text if self.reads_text else "Body")

    def body(self, key):
        return self.text

    def rewrite(self, key, text):
        self.text = text

    def tag(self, key, label):
        self.tags.append(label)

    def untag(self, key, label):
        self.tags.remove(label)

    def labels(self, key):
        return self.labelled

ALONE = {"merge": ["S-low"], "admin": ["S-low"]}


def allow_merges(case):
    """Every PR reads as an S-low work item's, for a test about what happens where the repo's `without_me` allows a merge."""
    patcher = mock.patch("workshop.without_me.merge_check", return_value=("", ["S-low"]))
    patcher.start()
    case.addCleanup(patcher.stop)


class OnAPr(unittest.TestCase):
    """A run that fixes your own PR, whose checks a test sets."""

    writes_notes = False  # set where a test about something else is asked for a design note

    URL = "https://example.test/o/r/pull/7"
    RED = [{"name": "test", "state": "FAILURE", "link": "https://ci.test/1"}]
    GREEN = [{"name": "test", "state": "SUCCESS", "link": "https://ci.test/2"}, {"name": "lint", "state": "SKIPPED", "link": ""}]

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.tools.writes_notes = self.writes_notes
        self.tools.behind, self.tools.pr = 1, {"isDraft": True}
        self.now = 1000.0
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: self.now)

    def later(self, run, seconds=CI_SETTLE + 1):
        self.now += seconds
        return self.engine.advance(run)


def edited(*lines):
    """A `-U0` diff that adds these lines to an existing test file."""
    return "\n".join(["diff --git a/tests/test_a.py b/tests/test_a.py", "--- a/tests/test_a.py", "+++ b/tests/test_a.py", "@@ -1,0 +2 @@", *(f"+{line}" for line in lines), ""])


def acted(engine):
    return [(e["what"], e["step"]) for e in engine.store.history() if e["type"] == "intervened"]

class FakeThrottle:
    def __init__(self):
        self.held = ""

    def hold_steps(self):
        return self.held

    def hold_new(self, active):
        return self.held

    def used_now(self, window):
        return 100

    def fallen(self, cut):
        return False

    def snapshot(self):
        return {"5h": 10, "7d": 20}

    def pace(self):
        return {"5h": (10, 3600.0), "7d": (20, 86400.0)}

def to_draft(*kept):
    """The work item pipeline up to its draft PR, plus any of the steps named that it leaves out. TicketCi, TicketCopilot and PrText cover those."""
    pipeline = load("ticket")
    return pipeline | {"steps": [s for s in pipeline["steps"] if (s["kind"] not in ("ci", "copilot") and s["id"] not in ("pr-text", "proof")) or s["id"] in kept]}

class FakeTools:
    """Agents are scripted: status says what each one is doing, write_on_prompt what it leaves."""

    writes_notes = False  # a test whose agent is asked for a design note, and is about something else, sets it

    def __init__(self, root):
        self.unread = set()
        self.root, self.work = root, root / "wt"
        self.identity = True
        self.statuses = {}
        self.packs_built = []
        self.screens = {}
        self.left, self.marks = {}, []  # the processes running under each mark, and each mark asked about
        self.panes, self.nudges = {}, []  # what each pane shows in full, and the agents told to carry on
        self.models = {}
        self.advisors = {}
        self.notes = []
        self.reviews, self.review_notes, self.open_already = [], None, False
        self.prompts, self.lines, self.started, self.closed = [], [], [], []
        self.told = []
        self.commands, self.stopped, self.limits = [], [], []
        self.envs, self.laid, self.proof_trees, self.missing, self.lay_fails, self.blocked, self.edited_under = [], [], [], [], False, [], []
        self.dead = set()  # pids of commands that were killed
        self.lined = []  # the start and end of each wait in line for a full suite
        self.touched_files, self.touched_between, self.held = [], (), {}  # held: name -> what HEAD holds there
        self.edited_files = []
        self.changed, self.commits, self.pushes = [], [], 0
        self.commit_fails = False
        self.built = False  # whether the branch holds a build, so a test writer gets the code from before it
        self.pr = ""
        self.created = 0
        self.ahead_count = 1
        self.worktrees = 0
        self.tracked = []
        self.reloads, self.threads_loaded, self.followed = [], 0, 0
        self.snapshots, self.tree = 0, None  # a tree set here is every snapshot's, as with no change
        self.removed, self.closed_workspaces, self.remove_fails, self.beside = [], [], False, False
        self.lost, self.boards, self.rerequested = set(), [], []
        self.denials, self.denied_text = [], {}
        self.hidden_calls, self.hidden_refused = [], []
        self.heads, self.ancestor = ["one", "two"], True
        self.behind_pr = False
        self.ci, self.ci_head = [], ""
        self.marked = {}
        self.talks, self.focused, self.edits_opened = [], "", []
        self.behind, self.ci_started = 0, []
        self.unanswered, self.at_work = set(), set()  # agents whose lookup fails, and panes holding an agent at work
        self.copilot_asked, self.copilot_reviewed, self.copilot_threads, self.answered_threads = 0, False, [], {}
        self.copilot_on = True
        self.made, self.secrets, self.secret_checks, self.rules, self.held, self.in_branch = [], [], [], [], [], []
        self.check_files, self.test_diff = [], ""
        self.edited_checks, self.test_diffs = {}, {}  # by the commit compared against
        self.files_on_disk, self.files_at = {}, {}
        self.local, self.befores, self.servers, self.bases, self.start_fails = None, [], {}, {}, False
        self.prompt_fails = ""  # the error herdr gives for a prompt it couldn't hand over
        self.blocked_start = ""  # the error herdr gives for an agent blocked as it starts
        self.busy = 0  # how many starts herdr refuses because the pane isn't a free shell yet
        self.reruns = []
        self.efforts, self.ttls, self.kept, self.launches = {}, {}, [], {}
        self.kept_launches = []
        self.replies, self.asked = [], []  # what claude answers, in turn, and each call it got
        self.reads, self.batched = Counter(), []
        self.unresolved_hosts = []
        self.read_token = ""  # set it to have the fake write which kind of token each start leaves in the local settings
        self.kinds = []  # (what wrote it, whether read-only) for each write of a token

    def claude(self, prompt, model, tools, **how):
        """With no reply set it says nothing, which keeps every finding."""
        self.asked.append({"prompt": prompt, "model": model, "tools": tools, **how})
        reply = self.replies.pop(0) if self.replies else ""
        if isinstance(reply, Exception):
            raise reply
        return {"result": reply, "model": "claude-sonnet-5-5", "models": ["claude-sonnet-5-5"], "turns": 2, "tokens_in": 500, "tokens_out": 20, "minutes": 0.5, "usd": 0.05}

    def patch(self, work, before, after):
        return f"diff {before} {after}"

    pack_fails: Exception | None = None

    def tree_id(self, work, ref):
        return ref

    def pack(self, work, before, after, skip=()):
        self.packs_built.append((before, after, list(skip)))
        if self.pack_fails:
            raise self.pack_fails
        return f"pack of {before} {after}"

    own_changes = {}  # a commit's own change, by commit: a commit with none listed is its own

    def same_work(self, work, was, now, base, sat=()):
        return self.own_changes.get(was, was) == self.own_changes.get(now, now)

    def denied_commands(self, work):
        return dict(self.denied_text)

    def timed_calls(self, work, since, until, wanted):
        return []

    def denied_calls(self, work, since, until):
        return list(self.denials)

    def unresolved(self, hosts):
        return [host for host in hosts if host in self.unresolved_hosts]

    def mark(self, pane, label):
        self.marked[pane] = label

    def start_ci(self, command, work, branch):
        self.ci_started.append((command, branch))

    def pr_context(self, url, work):
        thread = lambda resolved, body: {"isResolved": resolved, "isOutdated": False, "path": "a.py", "line": 3, "comments": {"nodes": [{"body": body, "author": {"login": "copilot"}}]}}  # noqa: E731
        return {"state": "OPEN", "isDraft": True, "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", "reviewDecision": "", "headRefOid": "abcdef12", "baseRefName": "dev",
                "checks": [{"name": "build", "state": "SUCCESS", "link": ""}], "reviewThreads": {"nodes": [thread(True, "fixed"), thread(False, "still\nopen")]},
                "reviews": {"nodes": []}, "comments": {"nodes": [{"body": "/azp run", "author": None}]}}

    def ci_status(self, command, work, branch):
        return f"run for {branch}"

    def rerun_checks(self, work, links):
        self.reruns.append(links)

    def run_head(self, pr, link):
        return self.heads[0]

    def ask_copilot(self, work, pr):
        self.copilot_asked += 1
        return self.copilot_on

    def copilot(self, work, pr, since):
        return self.copilot_reviewed, [t for t in self.copilot_threads if t["id"] not in self.answered_threads]

    def answer_thread(self, work, pr, comment, thread, body):
        self.answered_threads[thread] = (comment, body)

    def start_command(self, command, work, output, finished, then="", limit=0, stack_dump=0, env=None, line=None):
        if line:
            line.write_text("0", encoding="utf-8")  # the line was free
        self.envs.append(env)
        self.commands.append(command)
        self.then = then
        self.limits.append((limit, stack_dump))
        return 4242

    def in_line(self, work, since, until):
        return suite.in_line(self.lined, since, until)

    def running(self, pid):
        return pid not in self.dead

    def stop_command(self, pid):
        self.stopped.append(pid)

    def live_workshop(self, env, *argv):
        self.inner_calls = [*getattr(self, "inner_calls", []), (env, argv)]
        return ""

    def edits(self, work, since, path):
        return path in self.edited_files

    def touched(self, work, before, after):
        self.touched_between = (before, after)
        return self.touched_files

    blames = {}  # by file, the lines the branch changed, None where it holds no such line. The rest are old

    def blamed(self, work, since, path, first, last):
        self.blamed_since = since
        changed = self.blames.get(path, [])
        if isinstance(changed, Exception):
            raise changed
        return None if changed is None else [n for n in changed if first <= n <= last]

    def identity_ok(self, repo):
        return self.identity

    def pr_worktree(self, repo, number, base):
        self.work.mkdir(exist_ok=True)
        return self.work, "their-branch"

    shadow = ""  # why the clone's names can't be trusted, where it has a tag or branch named like one on origin

    def look_alikes(self, repo, *branches):
        self.looked = [branch for branch in branches if branch]
        if self.shadow:
            raise Shadowed(self.shadow)

    def fork_point(self, work, base, ref="HEAD"):
        return "abc123"

    def test_edits(self, work, fork, added=False):
        diff = self.test_diffs.get(fork, self.test_diff)
        return diff if added or "--- /dev/null" not in diff else ""

    since: int | Exception | None = 0  # lines changed since the handover
    timeline_events: list | Exception = []

    def changed_since(self, repo, url, base, fork, handed, merge_commit, head):
        self.measured = [*getattr(self, "measured", []), (url, base, fork, handed, merge_commit, head)]
        if isinstance(self.since, Exception):
            raise self.since
        return self.since

    escapes: dict = {}  # what followed a PR -> its reason and files

    def escape(self, repo, kind, by):
        return self.escapes[by]

    def timeline(self, url):
        if isinstance(self.timeline_events, Exception):
            raise self.timeline_events
        return self.timeline_events

    def lone_commit(self, work, url="", pr_head=""):
        return ""

    def submodule_repo(self, work):
        return ""

    def processes_in(self, work, panes=()):
        return []

    def panes_beside(self, panes):
        return self.beside

    def remove_worktree(self, repo, work, keep_branch=False):
        if self.remove_fails:
            raise ToolError("wt: worktree has uncommitted changes")
        self.removed.append(work)

    def checkout_at(self, repo, path, commit, base, branch):
        self.checkouts = [*getattr(self, "checkouts", []), (path, commit)]
        path.mkdir(parents=True, exist_ok=True)

    def remove_checkout(self, repo, work):
        self.removed.append(work)
        work.rmdir()

    def commit_tree(self, work, tree, parent):
        return f"commit of {tree} on {parent}"

    def add_checkout(self, repo, path, commit):
        self.checkouts = [*getattr(self, "checkouts", []), (path, commit)]
        path.mkdir(parents=True)

    def start_reviewer(self, folder, work, model, effort, base, servers, launch, limit, closed):
        """A test ends one by writing its answer and exit code into the folder."""
        self.reviewers = [*getattr(self, "reviewers", []), {"folder": folder, "work": work, "model": model, "effort": effort, "launch": launch, "limit": limit, "closed": closed}]
        return 5000 + len(self.reviewers)

    def since_checked(self, work, base, last):
        return "tree1" if self.contains(work, last) else ""

    def back_to_board(self, pane):
        self.boards.append(pane)

    def scratchpads(self, work, files):
        return Tools().scratchpads(work, files)  # real, over transcripts a test writes

    def scratchpads_in_use(self, files):
        return Tools().scratchpads_in_use(files)

    def remove_scratchpad(self, where):
        process = Tools().remove_scratchpad(where)
        process and process.wait()
        return process

    def rerequest(self, repo, number, also=()):
        self.rerequested.append(f"{repo}#{number}")
        self.also = list(also)

    standing = {}  # by PR URL: who approves it

    def read_watched(self, urls, approvals, healths):
        self.batched.append((list(urls), list(approvals)))
        return {}

    def counted(self, url):
        self.reads["/".join(url.split("/")[-4:-2])] += 1

    def approvers(self, url):
        self.counted(url)
        return list(self.standing.get(url, []))

    def close_workspace(self, pane):
        self.closed_workspaces.append(pane)

    def unpushed(self, work, branch, tip="HEAD"):
        return self.behind

    def delete_branch(self, repo, branch, at):
        self.deleted = [*getattr(self, "deleted", []), branch]

    def snapshot(self, work):
        self.snapshots += 1
        return self.tree or f"tree{self.snapshots}"

    def proof_snapshot(self, work):
        return self.proof_trees.pop(0) if self.proof_trees else "head-tree"

    contents: dict = {}  # what a touched file holds, by path, where a test tells one change from the next

    def blobs(self, work, ref):
        held = {path: text for (at, path), text in ((key, text) for key, text in self.files_at.items() if isinstance(key, tuple)) if at == ref}
        return held if ref == "abc123" else {path: self.contents.get(path, "new") for path in self.touched_files} | held

    def commands_run(self, work, since, until):
        return self.ran

    ran: dict | None = {}  # each command of the agents, by the id of its call

    def base_tree(self, work, base, head, files):
        return "base-tree", list(self.missing)

    def with_files(self, work, tree, files):
        return f"{tree}+{','.join(files)}"

    def in_the_way(self, work, head, base):
        return list(self.blocked)

    def committed(self, work, folder, paths):
        held = {name: self.held[name] for name in paths if name in self.held}
        same = [name for name, text in held.items() if (folder / name).read_text(encoding="utf-8") == text and (work / name).is_file() and (work / name).read_text(encoding="utf-8") == text]
        return same, [name for name, text in held.items() if (folder / name).read_text(encoding="utf-8") != text]

    def unlay(self, work, folder, names):
        left = []
        for name in names:
            path = work / name
            if path.is_file() and path.read_text(encoding="utf-8") not in {dict(self.held).get(name), (folder / name).read_text(encoding="utf-8")}:
                left.append(name)
            elif name in self.held:
                (work / name).write_text(self.held[name], encoding="utf-8")
            else:
                (work / name).unlink(missing_ok=True)
        return left

    def lay_tree(self, work, before, after):
        if self.lay_fails:
            raise ToolError("git checkout-index failed")
        self.laid.append(after)

    def kept_edits(self, work, base, head):
        return list(self.edited_under)

    def load_threads(self, work):
        self.threads_loaded += 1

    def export_before(self, work, base, into):
        if self.built:
            into.mkdir(parents=True)

    def head(self, work, ref="HEAD"):
        return self.heads[0]

    def follow_pr(self, work, branch, base, to=""):
        self.followed += 1
        if to:
            self.heads[0] = to
        else:
            self.heads.pop(0)

    own = 0  # commits the branch holds past its base

    def own_commits(self, work, since, tip="HEAD"):
        self.counted_since = since
        return self.own

    def reset_onto(self, work, base):
        self.reset = [*getattr(self, "reset", []), base]

    absent = frozenset()  # commits the checkout doesn't hold, whatever ancestor says of the rest
    merge_fails = False

    def contains(self, work, commit):
        return self.ancestor and commit not in self.absent

    clashes = ("a.py",)

    def clashing(self, work, commit):
        return list(self.clashes)

    def merge_in(self, work, commit):
        if self.merge_fails:
            raise Conflict("CONFLICT (content): Merge conflict in a.py")
        self.merged_in = [*getattr(self, "merged_in", []), commit]
        self.absent = self.absent - {commit}

    def on_pr(self, work, url, pr_head):
        return self.head(work) == pr_head or self.behind_pr

    def tracked_changes(self, work):
        return list(self.tracked)

    def worktree(self, repo, branch, base):
        self.worktrees, self.made_branch = self.worktrees + 1, branch
        self.work.mkdir(exist_ok=True)
        return self.work

    def linked(self, repo, path, label):
        if not Path(path).is_dir():  # as herdr refuses it
            raise ToolError("herdr worktree failed: worktree_not_found")
        self.labels = [*getattr(self, "labels", []), label]
        return "p1"

    def split(self, pane, path):
        return "p2"

    def workspace(self, path, label):
        return "w9:p1"

    def talk(self, pane, files, text):
        self.talks.append((pane, files, text))

    def open_edit(self, key):
        self.edits_opened.append(key)

    def focus(self, pane):
        self.focused = pane

    def pane_alive(self, pane):
        return pane not in self.lost

    def open_review(self, pane, work, base, reload=False):
        self.reviews.append((pane, base))
        self.reloads.append(reload)
        return [{"path": "a.py", "hunks": [{"newRange": [1, 5]}]}]

    def replace_notes(self, work, notes):
        self.review_notes = notes

    def cool(self):
        pass

    def author(self, url):
        return (self.pr.get("author") or {}).get("login", "") if isinstance(self.pr, dict) else ""

    def notify(self, title, body):
        self.notes.append(title)
        self.bodies = [*getattr(self, "bodies", []), body]

    def pr_state(self, url, fresh=False):
        return {"state": "OPEN", "isDraft": True, "baseRefName": "main", "reviewDecision": ""} | (self.pr if isinstance(self.pr, dict) else {})

    in_merge = False

    def merging(self, work):
        return self.in_merge

    def undo(self, work, old):
        return [f"git revert -m 1 {self.head(work)}"]

    def checks(self, url):
        return self.ci_head or self.heads[0], list(self.ci)

    stale = 0  # how many commits each PR is behind its base

    def against_base(self, url, head):
        return {"behind": self.stale, "base": "base1", "branch": "main", "mergeable": self.mergeable}

    required = ()  # the checks the base requires

    def required_checks(self, url, branch):
        return list(self.required)

    def behind(self, url, base, head):
        return self.stale

    def tested_base(self, url, head, checks, required):
        return ""

    def strict(self, url, branch):
        return False

    def commit_checks(self, repo, sha):
        return []

    def commit_sha(self, repo, ref):
        return "tip"

    def stale_below(self, url):
        return None

    below = ()  # the open layers under the PR

    def open_below(self, url):
        return [{"html_url": layer} for layer in self.below]

    def open_stack(self, url):
        return [*(layer["html_url"] for layer in self.open_below(url)), url] if self.in_stack(url) else []

    def stack_base(self, url):
        return "main"

    stacked = False  # whether GitHub lists the PR in an open stack, or the error its read raises

    asks_review = False  # whether the base's rules ask for a review, or the error their read raises

    def review_asked(self, url, base):
        if isinstance(self.asks_review, Exception):
            raise self.asks_review
        return self.asks_review

    blocked = ()  # who asked for changes

    def blockers(self, url):
        return list(self.blocked)

    def in_stack(self, url):
        if isinstance(self.stacked, Exception):
            raise self.stacked
        return self.stacked

    def update_branch(self, url, expected):
        self.updated = [*getattr(self, "updated", []), (url, expected)]

    parented = {}  # each commit's parents, as GitHub would list them

    def parents(self, url, sha):
        return self.parented.get(sha, [])

    forged = ()  # heads whose files differ from a clean merge of their parents

    def took_base(self, work, url, was, taken, now, base):
        return now not in self.forged

    mergeable = "MERGEABLE"
    reviews_said, comments_said, threads_said = (), (), ()

    def conversation(self, url, fresh=False):
        self.counted(url)
        return {"viewer": "me", "reviews": {"nodes": list(self.reviews_said)}, "comments": {"nodes": list(self.comments_said)}, "reviewThreads": {"nodes": list(self.threads_said)}}

    def health(self, url, fresh=False):
        self.counted(url)
        head, checks = self.checks(url)
        return {"mergeable": self.mergeable, "head": head, "checks": checks, "state": self.pr_state(url)["state"], "draft": self.pr_state(url)["isDraft"]}

    reaches = False

    def reached(self, repo, pr, commit, branches):
        self.asked_reach = [*getattr(self, "asked_reach", []), (repo, pr, commit, branches)]
        return self.reaches

    def background(self, work, since):
        return getattr(self, "pending", set())

    turn_over = float("inf")  # when the last turn ended: as it stands, no report ever changed after it

    def turn_end(self, work, files, since):
        return self.turn_over

    resets = 0.0  # when the limit that cut the last turn off resets

    def cut_off(self, work, since):
        return self.resets

    window = "seven_day"  # the one that cut it off

    def cut_window(self, work, since):
        return self.window if self.resets else transcripts.cut_window(work, since)

    hit_limit = False  # the last turn ended on a limit notice that gives no reset

    def limited(self, work, since):
        return self.hit_limit or bool(self.resets) or transcripts.limited(work, since)  # a test that writes a transcript reads it

    def replied(self, work, since):
        return transcripts.replied(work, since)

    api_failed = ("", False)  # the API error the last turn ended on, and whether its cause passes

    def api_error(self, work, since):
        return self.api_failed

    refused_model = ""  # Claude Code's words where it can't use the model

    def model_refused(self, work, since):
        return self.refused_model

    def hidden_touched(self, work, since, until, folder, public, base):
        self.hidden_public = public
        return list(self.hidden_calls), list(self.hidden_refused)

    def spent(self, work, since, until):
        return {"turns": 3, "model": "claude-sonnet-5-5", "tokens_in": 1000, "tokens_out": 50, "minutes": 1.5, "usd": 0.25, "peak_context": 600}

    def close_pane(self, pane):
        self.closed.append(pane)

    def title(self, pane, label):
        self.titles = {**getattr(self, "titles", {}), pane: label}

    def point_review(self, work, pane):
        self.pointed = [*getattr(self, "pointed", []), pane]

    def left_running(self, mark):
        self.marks.append(mark)
        return list(self.left.get(mark, []))

    silent = ""

    def begin_tick(self):
        self.silent = ""
        self.unread = set()

    def agent_status(self, name):
        if name in self.unanswered:
            raise Unanswered(f"Can't tell whether agent {name} is alive. herdr agent get failed")
        return self.statuses.get(name, "gone")

    def pane_agent_active(self, pane):
        return pane in self.at_work

    def screen(self, pane):
        return self.screens.get(pane, "")[-300:]

    def screen_text(self, pane):
        return self.screens.get(pane, "")

    def pane_text(self, pane):
        return self.panes.get(pane, "")

    def tell(self, name, text):
        if self.prompt_fails:
            raise ToolError(self.prompt_fails)
        self.told.append((name, text))

    def nudge(self, name, pane, text):
        self.nudges.append((name, pane, text))

    def local_settings(self, work):
        return self.local

    def restore_settings(self, work, text):
        self.local = text

    def _local(self, how, read_only, extra=None):
        self.kinds.append((how, read_only))
        return json.dumps((extra or {}) | ({"env": {"GH_TOKEN": "read" if read_only else "build"}} if self.read_token else {}))

    def keep_settings(self, work, model="", advisor="", before=None, servers=None, base="", effort="", ttl="", launch=None, read_only=False, run_folder=None):
        self.kept_folders = [*getattr(self, "kept_folders", []), run_folder]
        self.kept_launches.append(launch)
        self.kept.append((before, model, advisor, effort, ttl))
        self.local = self._local("keep", read_only, {"model": model, "effortLevel": effort, "promptCacheTtl": ttl})
        return self.local

    def kind(self, read_only):
        return ("read" if read_only else "build") if self.read_token else ""

    def redacted(self, text):
        return text.replace("build", "<token>").replace("read", "<token>") if self.read_token else text

    def start_agent(self, name, pane, files, model="", advisor="", work=None, servers=None, before=None, wrote=None, base="", effort="", ttl="", launch=None, handover=False, *, flag, read_only=False, own=None):
        self.owns = {**getattr(self, "owns", {}), name: own}
        self.handovers = [*getattr(self, "handovers", []), handover]
        self.efforts[name], self.ttls[name] = effort, ttl
        self.launches[name] = launch
        self.befores.append(before)
        self.servers[name], self.bases[name] = servers, base
        self.local = self._local("start", read_only, {"by": "workshop"})
        if wrote:
            wrote(self.local)
        if self.busy:
            self.busy -= 1
            raise ToolError('herdr agent failed: {"error":{"code":"agent_pane_busy","message":"agent target pane p1 is not an available shell"},"id":"cli:agent:start"}')
        if self.start_fails:
            raise ToolError("herdr agent failed: agent_pane_not_found")
        if self.blocked_start:  # herdr keeps the agent, blocked, under its name
            self.statuses[name] = "blocked"
            raise ToolError(self.blocked_start)
        self.started.append(name)
        self.files = files
        self.models[name] = model
        self.advisors[name] = advisor
        self.statuses[name] = "idle"

    def prompt(self, name, text):
        if self.prompt_fails:
            raise ToolError(self.prompt_fails)
        # A step sends a line pointing at its prompt file: keep the line and what it points at, as the agent reads both.
        pointed = re.search(r"read `([^`]+)` and follow it\.$", text, re.IGNORECASE)
        self.lines.append(text)
        self.prompts.append((name, text + "\n\n" + Path(pointed[1]).read_text(encoding="utf-8") if pointed else text))
        held = re.search(r"following `([^`]+)`", text)
        read = self.prompts[-1][1] + (Path(held[1]).read_text(encoding="utf-8") if held else "")
        if self.writes_notes and (asked := re.search(r"write `([^`]*design-note\.md)`", read)):
            Path(asked[1]).write_text("KIND: several\nRULE: none ends them all\n")
        self.statuses[name] = "working"

    def changes(self, work):
        return list(self.changed)

    def remote_tip(self, work, branch):
        return self.tips.get(branch, "")

    def made_here(self, work, commit):
        return commit in self.made

    at_risk = []  # what a force push would drop of someone else's

    def made_elsewhere(self, work, branch, tip, known):
        return bool(self.at_risk)

    def lost_work(self, work, branch, tip, known):
        return list(self.at_risk)

    def branch_secrets(self, work, base):
        return list(self.in_branch)

    def secrets_committed(self, work, since, base):
        self.secret_checks.append((since, base))
        return list(self.secrets)

    def rule_changes(self, work, base):
        return list(self.rules)

    def check_changes(self, work, base):
        return list(self.check_files)

    def check_edits(self, work, old):
        return list(self.edited_checks.get(old, []))

    def read_file(self, path):
        return self.files_on_disk.get(path)

    def file_at(self, work, ref, path):
        return self.files_at.get((ref, path), self.files_at.get(ref))

    def listed_at(self, work, ref, folder):
        return sorted(path for at, path in (key for key in self.files_at if isinstance(key, tuple)) if at == ref and path.startswith(f"{folder}/"))

    diff: list = []

    def scan(self, work, since):
        return getattr(self, "scans", "")

    def changed_parts(self, work, base, ref="HEAD"):
        return plan_check.changed(work, base) if (work / ".git").exists() else []  # only a test that makes a repo has parts to read

    def planned_parts(self, work, planned):
        return plan_check.planned_parts(work, planned) if (work / ".git").exists() else planned

    size = 0  # the lines the size flag counts

    def sized_lines(self, work, base):
        return self.size

    def changed_lines(self, work, base):
        if isinstance(self.diff, Exception):
            raise self.diff
        return list(self.diff)

    def commit_all(self, work, message):
        if self.commit_fails:
            raise ToolError("git commit failed: empty ident name")
        self.commits.append(message)
        self.tracked = []  # committed, so nothing is left in the checkout
        return list(self.held)

    def ahead(self, work, base):
        return self.ahead_count

    def mark_ready(self, work, pr):
        self.readied = pr

    def mark_draft(self, work, pr):
        self.drafted = pr

    def review_open(self, work):
        return self.open_already

    def push(self, work, branch):
        if self.tips.get(branch) in self.absent:
            raise ToolError("git push failed: non-fast-forward")
        self.pushes += 1
        self.tips = {**self.tips, branch: self.head(work)}

    def current_branch(self, work):
        return getattr(self, "on_branch", getattr(self, "made_branch", ""))

    def checked_out(self, work, branch):
        return True  # runs share the one checkout here, so it's on each one's branch

    branch_kept = True

    def has_branch(self, repo, branch):
        return self.branch_kept

    def unseen_work(self, work, main):
        return ""

    def discard(self, work, paths):
        self.discarded = [*getattr(self, "discarded", []), *paths]
        self.changed = [line for line in self.changed if line[3:] not in paths]

    def find_pr(self, work, branch):
        return self.pr

    branches = {}  # by PR URL, the branch GitHub says it is from

    def head_branch(self, url):
        return self.branches.get(url, "")

    def create_pr(self, work, branch, base, title, body):
        self.created += 1
        self.created_with = (title, body)
        self.pr = "https://example.test/pr/1"
        return self.pr

    def edit_pr(self, work, pr, title, body):
        self.edited = [*getattr(self, "edited", []), (pr, title)]

    def edit_pr_body(self, work, pr, body):
        self.pr_bodies = [*getattr(self, "pr_bodies", []), (pr, body)]

    tips, conflict = {}, False

    def tip(self, work, branch):
        return self.tips.get(branch, self.heads[0])

    def move_onto(self, work, base, old):
        if self.conflict:
            raise Conflict("moving onto x hit a conflict")
        self.moved = [*getattr(self, "moved", []), (base, old)]

    def force_push(self, work, branch, lease=""):
        self.forced = [*getattr(self, "forced", []), branch]
        self.leases = [*getattr(self, "leases", []), lease]

    def retarget(self, work, pr, base):
        self.retargeted = (pr, base)

def stacked_on_a_conflict(case, run):
    """Puts the run on a PR below that has new commits which clash with it."""
    case.engine.store.save(Run(repo=run.repo, key="DE-0", repo_path=run.repo_path, base="main", pipeline=run.pipeline, branch="workshop/de-0"))
    run = case.engine.store.load(run.repo, run.key)
    run.below, run.below_head, run.base, run.phase, run.unvetted = "DE-0", "abc123", "workshop/de-0", "", ""  # restack skips a step under way or not yet checked
    case.engine.save(run)
    case.tools.tips, case.tools.ancestor, case.tools.conflict = {"workshop/de-0": "new"}, False, True


class Case(unittest.TestCase):
    writes_notes = False  # set where a test about something else is asked for a design note

    def change_later(self, path, text):
        """Rewrites a file but keeps its modified time. Until the test ends, `Path.stat` and `Path.lstat` read a change time a second on."""
        modified, real = path.stat().st_mtime_ns, Path.stat
        path.write_text(text, encoding="utf-8")
        os.utime(path, ns=(modified, modified))

        def stat(file, **kwargs):
            found = real(file, **kwargs)
            if file != path:
                return found
            fields = {name: getattr(found, name) for name in dir(found) if name.startswith("st_")}
            return SimpleNamespace(**{**fields, "st_ctime": found.st_ctime + 1, "st_ctime_ns": found.st_ctime_ns + 10**9})

        later = mock.patch.multiple(Path, stat=stat, lstat=lambda file: stat(file, follow_symlinks=False))
        later.start()
        self.addCleanup(later.stop)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tools = FakeTools(self.root)
        self.tools.writes_notes = self.writes_notes
        self.source = FakeSource()
        self.now = 1000.0
        self.throttle = FakeThrottle()
        self.engine = self.fresh_engine()

    def fresh_engine(self):
        # A new engine on the same state folder: what a crash and restart leaves.
        return Engine(self.tools, Store(self.root / "state"), lambda run: self.source, self.throttle, lambda: self.now)

    def kept(self):
        path = self.engine.store.root / "runs" / "repo--DE-1"
        path.mkdir(exist_ok=True)
        return path

    def start(self):
        return self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source)

    def finish_agent(self, run, agent, step, text="done"):
        (self.kept() / f"{step}.md").write_text(f"## Decision\n\nAsk: B?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n\n{text}", encoding="utf-8")
        self.tools.statuses[agent] = "idle"
        return self.engine.advance(run)

    def to_verify(self):
        run = self.start()
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        return self.finish_agent(run, run.step_agent, "build")

    def park_gone(self, run):
        """A gone agent starts again once, so it takes two goes to stop the run."""
        for _ in range(2):
            self.tools.statuses[run.step_agent or run.agent] = "gone"
            run = self.engine.advance(run)
        self.assertEqual(run.stands, "stop")
        return run

TEMPLATE = "## Description\n<!-- what and why -->\n\n## Related Issue\n<!-- the work item -->\n"

HOOKS = '{"hooks": {"Stop": ["x"]}}'
