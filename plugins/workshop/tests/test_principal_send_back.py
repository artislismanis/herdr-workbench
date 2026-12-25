"""Each label of a send-back names whoever sent it."""

import isolation  # noqa: F401
import unittest
from unittest import mock

import test_own_rework
import test_principal_words
from test_note import PLAIN
from workshop import __main__ as cli


class SentBack(test_own_rework.Reply):
    def test_a_send_back_from_a_stopped_run_says_the_principal_sent_it(self):
        run = self.planned()
        self.assert_built(run)
        self.engine._park(run, "It broke.", "broken")
        self.engine.save(run)
        self.engine.principal = True
        run = self.engine.retry(run, "Keep the old name.", to="reply")
        self.engine.principal = False
        run = self.report(run)  # `assert_waits` also refuses the `own_rework` that the first plan logged
        self.assertEqual((run.stands, run.current["id"], run.reason_code), ("wait", "approve", "gate"), run.reason)
        self.assertIn("the Principal, an agent, sent a plan of this run back", run.reason)


class Cause(test_principal_words.Sent):
    def test_the_plan_of_your_review_never_reads_as_the_principals(self):
        self.to_build(PLAIN)
        run = self.load()
        run.sent_back_by = "principal"  # as a no of the Principal at a gate leaves it
        self.engine.save(run)
        (self.kept() / "rework.md").write_text("Use the new parser.\n", encoding="utf-8")
        with mock.patch.object(self.engine, "delivered", return_value=True):
            self.engine.rework(self.load())
        self.assertTrue((self.kept() / "rework-plan.md").exists(), "your review's plan was not taken back")
        self.tools.replies = ["tests"]
        cli.suggest_cause(self.engine, self.root, self.load())
        self.assertIn("Pick why a person sent this work back.", self.tools.asked[-1]["prompt"])


if __name__ == "__main__":
    unittest.main()
