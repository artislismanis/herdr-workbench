import isolation  # noqa: F401
import json
import unittest

from test_engine_interventions import to_draft
from test_hidden_check import ENTRIES, WITH_QA, Checked, hidden


class SendOnFromARewrite(Checked):
    def writer_stop(self):
        run = self.build(self.to_implement(WITH_QA))
        run = self.build(self.red(run, 1, 0))
        self.tools.replies = ["1 | test | too much"]
        self.write_again(self.red(run, 1, 0), report="Nothing to test.\nVERDICT: BLOCKED\n")
        return self.engine.store.load("repo", "DE-1")

    def test_send_to_implement_goes_to_implement(self):
        run = self.engine.send_to(self.writer_stop(), "implement", "Look at the lock first.")
        self.assertEqual(run.current["id"], "implement")

    def test_send_to_qa_reaches_qa(self):
        run = self.writer_stop()
        seen = len(self.engine.store.history())
        self.engine.send_to(run, "qa", "")
        self.assertIn("qa", [e["step"] for e in self.engine.store.history()[seen:] if e["type"] == "step"])


class AStoppedRewriteKeepsTheTests(Checked):
    def stopped(self):
        """A rewrite whose writer stops before it writes a file."""
        run = self.twice("1 | test | too much")
        return self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: BLOCKED\n")

    def assert_the_last_tests_run(self, run):
        self.assertEqual((run.current["id"], run.phase), ("proof", "proof-hidden-0"))
        self.assertEqual(run.hidden_entries, ENTRIES)

    def test_a_passed_rewrite_leaves_proof_the_last_finished_tests(self):
        self.assert_the_last_tests_run(self.engine.accept(self.stopped()))

    def test_a_rewrite_left_for_the_builder_leaves_proof_the_last_finished_tests(self):
        run = self.engine.send_to(self.stopped(), "implement", "")
        self.assert_the_last_tests_run(self.build(run))

    def test_a_passed_set_that_wasnt_handed_back_gives_way_to_the_last_one(self):
        run = self.twice("1 | test | too much")
        folder = self.kept() / "hidden-tests"
        partial = {"lines": [{"line": 1, "reason": "Not yet."}, {"line": 2, "reason": "Not yet."}]}
        (folder / "manifest.json").write_text(json.dumps(partial), encoding="utf-8")
        run = self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: BLOCKED\n")
        self.assert_the_last_tests_run(self.engine.accept(run))
        self.assertEqual(hidden.earlier(folder), [])


class SendToTheWriterAfterAWrongAgainStop(Checked):
    def sent(self):
        run = self.write_again(self.twice("1 | test | too much"))
        self.tools.replies = ["1 | test | still too much"]
        return self.engine.send_to(self.red(run, 1, 0), "acceptance-tests", "")

    def test_the_writer_is_told_which_tests_are_wrong(self):
        self.sent()
        prompt = self.saved_prompt("acceptance-tests")
        self.assertIn("hidden-tests/rewrite.md", prompt)
        self.assertIn("write a new test", prompt.lower())
        self.assertNotIn("still too much", prompt)

    def test_a_report_that_repeats_the_reason_is_told(self):
        run = self.write_again(self.sent(), report="It was wrong: still too much\nVERDICT: READY\n")
        self.assertIn("The report repeats a reason", self.tools.prompts[-1][1])
        self.assertEqual(run.current["id"], "acceptance-tests")

    def test_a_finished_rewrite_leaves_nothing_to_write_again(self):
        run = self.write_again(self.sent())
        self.assertEqual(run.current["id"], "implement")
        self.assertFalse((self.kept() / "hidden-tests" / "rewrite.md").exists())

    def test_a_passed_stop_of_that_writer_keeps_the_tests(self):
        run = self.sent()
        run = self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: BLOCKED\n")
        run = self.build(self.engine.accept(run))
        self.assertEqual(run.phase, "proof-hidden-0")

    def test_a_restart_drops_what_the_check_said(self):
        self.sent()
        self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.assertFalse((self.kept() / "hidden-tests" / "rewrite.md").exists())


if __name__ == "__main__":
    unittest.main()
