import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import DROPPED, MERGING  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from fakes import Case, to_draft  # noqa: E402

URL = "https://github.com/o/r/pull/9"


class GoEnds(Case):
    """Your go on a merge covers the code you saw, so a run that goes back to work takes its PR out of MERGING."""

    def go(self, run, lister=""):
        """Your go, saved while the PR waits for checks, as `workshop merge` leaves it."""
        run.pr = URL
        self.engine.save(run)
        self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": 1000.0, "rounds": 1, "run": lister}})
        return run

    def gate(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def delivered(self):
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.status, "done")
        return run

    def ended(self, why):
        self.assertEqual(self.engine.store.read(MERGING), {})
        self.assertIn(why, self.engine.store.read(DROPPED)[URL]["why"])
        self.assertEqual([e["pr"] for e in self.engine.store.history() if e["type"] == "merge_held"], [URL])

    def test_a_reject_at_a_gate_takes_the_pr_out(self):
        run = self.go(self.gate())
        self.engine.reject(run, "No")
        self.ended("DE-1 was rejected and is back at work")

    def test_a_reject_to_a_step_at_a_gate_takes_the_pr_out(self):
        run = self.go(self.gate())
        self.engine.reject(run, "No", to="tasks")
        self.ended("DE-1 was rejected back to tasks")

    def test_a_reject_to_a_step_in_self_review_takes_the_pr_out(self):
        run = self.go(self.delivered())
        self.engine.reject(run, "No", to="implement")
        self.ended("DE-1 went back to work")

    def test_a_rework_from_self_review_takes_the_pr_out(self):
        run = self.go(self.delivered())
        (self.kept() / "rework.md").write_text("Rename x to y.", encoding="utf-8")
        self.engine.rework(run)
        self.ended("DE-1 went back to work after self-review")

    def test_a_retry_takes_the_pr_out(self):
        run = self.go(self.park_gone(self.to_verify()))
        self.engine.retry(run)
        self.ended("DE-1 was retried")

    def test_a_resume_takes_the_pr_out(self):
        run = self.go(self.park_gone(self.to_verify()))
        self.engine.resume(run)
        self.ended("DE-1 was resumed")

    def test_a_restart_takes_the_pr_out_before_the_new_run_has_one(self):
        self.go(self.to_verify())
        run = self.engine.start("repo", "DE-1", self.root, "main", load("ticket"), self.source, restart=True)
        self.assertEqual(run.pr, "")
        self.ended("DE-1 was restarted")

    def test_a_fix_or_a_reply_on_the_pr_takes_it_out(self):
        for key, flags in (("ci-9", {"fixing": True}), ("conflict-9", {"fixing": True, "resolving": True}), ("reply-9", {"replying": True})):
            with self.subTest(key=key):
                self.setUp()
                self.go(self.to_verify())
                self.engine.start("repo", key, self.root, "main", load("fix-ci"), self.source, pr=URL, **flags)
                self.ended(f"{key} has a new run on it")

    def test_a_review_of_someone_elses_pr_leaves_a_go_alone(self):
        self.go(self.to_verify())
        self.engine.start("repo", "pr-9", self.root, "main", load("fix-ci"), self.source, pr=URL)
        self.assertIn(URL, self.engine.store.read(MERGING))
        self.assertEqual(self.engine.store.read(DROPPED), {})

    def test_a_pr_with_no_go_is_left_as_it_was(self):
        run = self.gate()
        run.pr = URL
        self.engine.reject(run, "No")
        self.assertEqual((self.engine.store.read(MERGING), self.engine.store.read(DROPPED)), ({}, {}))

    def test_the_run_that_listed_the_pr_holds_it_and_is_told_by_the_next_tick(self):
        lister = self.engine.store.files(self.engine.start("repo", "DE-0", self.root, "main", to_draft(), self.source))
        (lister / "merges.md").write_text(f"{URL}\n", encoding="utf-8")
        (lister / "merge-heads.json").write_text(json.dumps({URL: "a1"}), encoding="utf-8")
        run = self.go(self.gate(), lister="repo/DE-0")
        self.engine.reject(run, "No")
        held = json.loads((lister / "merge-heads.json").read_text(encoding="utf-8"))
        self.assertEqual(held["held"][URL], "DE-1 was rejected and is back at work")  # so merge_listed merges nothing on the old go
        self.assertEqual(self.engine.store.read(DROPPED)[URL]["told"], False)  # the tick answers it, as the engine can't call merge_listed
