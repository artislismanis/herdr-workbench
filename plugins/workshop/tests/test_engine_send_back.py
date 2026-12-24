import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.boardview import versions  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.stats import stats_data  # noqa: E402
from fakes import Case, acted  # noqa: E402

LATER = ("implement.md", "implement-1.md", "qa.md", "qa.exit", "proof.md", "evidence.md", "departures.md", "ai-review.md", "ai-review-1.md", "notes.json", "notes-1.json", "checked.json", "pr-text.md", "pr.md", "findings.json")
FINDING = "## Findings\n\n### F1 blocking: it breaks\n\napp.py:1\n\n"


class SendBack(Case):
    def at_gate(self):
        pipeline = load("gated")
        pipeline["steps"].insert(-1, next(s for s in load("ticket")["steps"] if s["id"] == "pr-text"))
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def seed(self):
        for name in LATER:
            (self.kept() / name).write_text(f"old {name}\n", encoding="utf-8")
        unsettled = {"id": "F1", "kind": "blocking", "summary": "it breaks", "files": [], "step": "ai-review", "round": 1, "model": "", "outcome": "", "reason": "", "settled": 0, "tree": "", "logged": False}
        (self.kept() / "findings.json").write_text(json.dumps({"F1": unsettled}), encoding="utf-8")

    def assert_set_aside(self):
        for name in LATER:
            self.assertFalse((self.kept() / name).exists(), name)
            self.assertEqual((self.kept() / f"stale-1.{name}").exists(), True, name)

    def delivered(self):
        """Through a first review that sent the work back once, so there are earlier rounds, to a draft."""
        run = self.to_verify()
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", f"{FINDING}VERDICT: CHANGES_NEEDED\n")
        run = self.finish_agent(run, run.step_agent, "implement")
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.status, "done")
        return run

    def events(self, kind):
        return [e for e in self.engine.store.history() if e["type"] == kind]

    def test_from_the_approve_gate_to_tasks_sets_later_reports_aside(self):
        run = self.at_gate()
        self.seed()
        run = self.engine.reject(run, "The plan is wrong", to="tasks")
        self.assertEqual((run.current["id"], run.status), ("tasks", "running"))
        self.assertIn("The plan is wrong", (self.kept() / "feedback.md").read_text())
        self.assert_set_aside()
        self.assertIn("A person rejected your task list", (self.kept() / "prompt-tasks-2.md").read_text())
        self.assertEqual([(e["id"], e["outcome"], e["reason"]) for e in self.events("finding")], [("F1", "open", "sent back to tasks")])
        self.assertEqual([(e["step"], e["sender"], e["verdict"]) for e in self.events("sent_to")], [("tasks", "approve", "REJECTED")])
        self.assertEqual(acted(self.engine)[-1], ("reject", "approve"))
        self.assertEqual(stats_data(self.engine.store.history(), {})["sent_back"], {"you": 1})

    def test_a_second_send_back_keeps_the_first_ones_copies(self):
        run = self.at_gate()
        self.seed()
        run = self.engine.reject(run, "One", to="tasks")
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        (self.kept() / "implement.md").write_text("second\n")
        self.engine.reject(run, "Two", to="tasks")
        self.assertEqual((self.kept() / "stale-1.implement.md").read_text(), "old implement.md\n")
        self.assertEqual((self.kept() / "stale-2.implement.md").read_text(), "second\n")

    def test_a_reject_without_a_step_sets_nothing_aside(self):
        run = self.at_gate()
        self.seed()
        run = self.engine.reject(run, "Not yet")
        self.assertEqual(run.current["id"], "tasks")
        self.assertEqual([name for name in LATER if not (self.kept() / name).exists()], [])
        self.assertEqual(list(self.kept().glob("stale-*")), [])

    def test_from_self_review_the_run_goes_on_from_tasks(self):
        run = self.delivered()
        run.opened = True
        (self.kept() / "rework.md").write_text("an agreed plan nobody built\n")
        for name in ("notes.json", "notes-1.json"):
            (self.kept() / name).write_text('[{"file": "a.py", "line": 2, "note": "Old"}]')
        run = self.engine.reject(run, "Wrong approach", to="tasks")
        self.assertEqual((run.current["id"], run.status, run.opened), ("tasks", "running", False))
        self.assertEqual(self.tools.drafted, run.pr)
        self.assertEqual(self.source.moves[-1], "working")
        self.assertEqual([p.name for p in self.kept().glob("ai-review*")], [])
        self.assertFalse((self.kept() / "rework.md").exists())
        self.assertEqual(run.passed, {})
        self.assertEqual(run.reviewed, "")
        self.assertEqual(acted(self.engine)[-1][0], "self-review")
        self.assertEqual(len(self.events("rework")), 1)
        self.assertEqual(self.events("rejected"), [])
        self.assertEqual(stats_data(self.engine.store.history(), {})["sent_back"], {"ai-review": 1, "you": 1})

        self.assertIn("A person rejected your task list", (self.kept() / "prompt-tasks-2.md").read_text())
        self.assertIn("Loaded 0 note(s)", self.engine.review(run))
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        implement = sorted(self.kept().glob("prompt-implement-*.md"), key=lambda p: p.stat().st_mtime_ns)[-1].read_text()
        self.assertNotIn("This step ran before", implement)
        self.assertNotIn("feedback.md", implement)  # the new plan holds what your note asked
        run = self.finish_agent(run, run.step_agent, "implement")
        self.assertEqual(run.current["id"], "ai-review")
        review = (self.kept() / "prompt-ai-review-3.md").read_text()
        self.assertIn("independent reviewer", review)
        self.assertNotIn("stale-", review)
        self.assertEqual(list(self.kept().glob("ai-review-*.md")), [])
        self.assertEqual(run.reviewed, "")
        run = self.finish_agent(run, run.step_agent, "ai-review", f"{FINDING}VERDICT: CHANGES_NEEDED\n")
        self.assertEqual(run.current["id"], "implement")  # F1 of a new plan isn't the old F1, and goes back
        fix = sorted(self.kept().glob("prompt-implement-*.md"), key=lambda p: p.stat().st_mtime_ns)[-1].read_text()
        self.assertIn(str(self.kept() / "ai-review.md"), fix)

    def test_a_step_other_than_tasks_is_pointed_at_the_note_until_it_passes(self):
        run = self.engine.reject(self.delivered(), "Do it the other way", to="implement")
        self.assertEqual(run.current["id"], "implement")
        prompt = sorted(self.kept().glob("prompt-implement-*.md"), key=lambda p: p.stat().st_mtime_ns)[-1].read_text()
        self.assertIn("feedback.md", prompt)
        self.assertIn("This step ran before", prompt)  # its own report stays for it to start from
        self.assertTrue(run.heed_note)
        self.assertFalse(self.finish_agent(run, run.step_agent, "implement").heed_note)

    def test_a_reviewer_chosen_as_the_step_starts_over(self):
        run = self.delivered()
        for name in ("notes.json", "notes-1.json"):
            (self.kept() / name).write_text('[{"file": "a.py", "line": 2, "note": "Old"}]')
        earlier = sorted(p.name for p in self.kept().glob("ai-review*.md"))
        run = self.engine.reject(run, "Look again", to="ai-review")
        self.assertEqual(run.current["id"], "ai-review")
        for name in (*earlier, "notes.json", "notes-1.json"):
            self.assertTrue((self.kept() / f"stale-1.{name}").exists(), name)
        self.assertEqual(list(self.kept().glob("ai-review*.md")), [])
        prompt = sorted(self.kept().glob("prompt-ai-review-*.md"), key=lambda p: p.stat().st_mtime_ns)[-1].read_text()
        self.assertIn("independent reviewer", prompt)
        self.assertNotIn("stale-", prompt)
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertIn("Loaded 0 note(s)", self.engine.review(run))

    def test_a_skipped_step_passes_the_note_on_to_the_next_agent(self):
        run = self.engine.reject(self.delivered(), "Check again", to="qa")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("feedback.md", sorted(self.kept().glob("prompt-ai-review-*.md"), key=lambda p: p.stat().st_mtime_ns)[-1].read_text())

    def test_a_merged_pr_is_never_sent_back(self):
        run = self.at_gate()
        run.merged_by = "them"
        with self.assertRaisesRegex(KeyError, "Choose from: none"):
            self.engine.reject(run, "No", to="tasks")
        self.assertEqual(list(self.kept().glob("stale-*")), [])

    def test_a_bad_target_leaves_the_run_as_it_was(self):
        run = self.at_gate()
        self.seed()
        before, seen = (self.engine.store.load(run.repo, run.key), len(self.engine.store.history()))
        for to in ("nope", "approve", "implement"):
            with self.subTest(to), self.assertRaisesRegex(KeyError, "Choose from: tasks"):
                self.engine.reject(run, "No", to=to)
        self.assertEqual((self.engine.store.load(run.repo, run.key), len(self.engine.store.history())), (before, seen))
        self.assertFalse((self.kept() / "feedback.md").exists())
        self.assertEqual(list(self.kept().glob("stale-*")), [])

    def test_a_run_that_is_neither_at_a_gate_nor_in_self_review_is_refused(self):
        with self.assertRaisesRegex(KeyError, "isn't at a gate"):
            self.engine.reject(self.start(), "No", to="tasks")

    def test_a_proposals_no_takes_no_step(self):
        run = self.at_gate()
        run.current["proposals"] = True
        with self.assertRaisesRegex(KeyError, "takes no step. Say it with `workshop answer"):
            self.engine.reject(run, "No", to="tasks")

    def test_the_boards_rounds_include_what_was_set_aside(self):
        paths = tuple(f"/r/{name}" for name in ("a.md", "a-1.md", "stale-1.a.md", "stale-1.a-1.md"))
        self.assertEqual(versions("a.md", paths), ("/r/a.md", [(3, "/r/a-1.md"), (2, "/r/stale-1.a.md"), (1, "/r/stale-1.a-1.md")]))


if __name__ == "__main__":
    unittest.main()
