import isolation  # noqa: F401
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fakes import FakeSource, FakeThrottle, FakeTools
from workshop.engine import Engine
from workshop.pipeline import load
from workshop.sources import PullRequestSource
from workshop.store import Store

URL = "https://example.test/o/r/pull/7"
DETAILS = {"title": "A change", "body": "x", "url": URL, "state": "OPEN", "isCrossRepository": False, "baseRefName": "main"}


class PostedMidRound(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tools = FakeTools(self.root)
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: PullRequestSource(self.root), FakeThrottle(), clock=lambda: 1000.0)

    def start(self, **more):
        with mock.patch.object(PullRequestSource, "details", return_value=DETAILS):
            return self.engine.start("r", "pr-7", self.root, "main", load("review"), PullRequestSource(self.root), commands={"qa": "make test"}, pr=URL, **more)

    def to_review(self, run):
        files = self.engine.store.files(run)
        (files / "qa.exit").write_text("0\n")
        run = self.engine.advance(run)
        (files / "ai-review.md").write_text("VERDICT: COMMENT\n")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def test_a_draft_for_new_commits_has_not_ended_the_run(self):
        self.tools.heads = ["one", "two", "two", "two"]
        self.to_review(self.start())
        again = self.start(restart=True)
        self.engine.posted(again)  # the last round's review, while this one works
        again = self.to_review(again)
        self.assertEqual((again.posted, again.reviewed, again.with_you), ("one", "two", True))
        self.assertEqual(again.outcome, "")

    def test_an_event_carries_the_outcome_when_the_commit_is_the_same(self):
        self.tools.heads = ["one"]
        first = self.to_review(self.start())
        self.engine.posted(first)
        self.engine.leave(first)
        self.tools.heads = ["one", "one"]  # the new checkout follows the PR once
        again = self.start(restart=True)
        self.engine.posted(again)
        again = self.to_review(again)
        self.assertEqual(again.outcome, "reviewed")
        events = self.engine.store.events(again)
        last = max(n for n, e in enumerate(events) if e["type"] == "claimed")
        self.assertIn("reviewed", [e.get("outcome") for e in events[last:]])
