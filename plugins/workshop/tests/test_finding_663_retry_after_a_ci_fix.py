"""A stop for a person is no failed fix, so a retry after it sends the CI fix prompt."""

import isolation  # noqa: F401
import unittest

import test_engine_keeping as keeping


class RetryAfterACiFix(keeping.Case):
    writes_notes = keeping.WorkItemCi.writes_notes
    RED = keeping.WorkItemCi.RED
    start = keeping.WorkItemCi.start
    at_ci = keeping.WorkItemCi.at_ci
    later = keeping.WorkItemCi.later
    red_then_fixed = keeping.WorkItemCi.red_then_fixed

    def test_a_retry_after_one_fix_and_a_stop_sends_the_ci_fix_prompt(self):
        run = self.red_then_fixed(self.at_ci(), "VERDICT: FIXED\n")
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.current["id"], run.phase), ("ci", "pushed"))
        run = self.red_then_fixed(run, "VERDICT: NEEDS_YOU\n")
        self.assertEqual((run.stands, run.current["id"]), ("stop", "build"))
        folder = self.engine.store.files(run)
        sent = set(folder.glob("prompt-build-*.md"))
        run = self.engine.retry(run)
        again = set(folder.glob("prompt-build-*.md")) - sent
        self.assertEqual(len(again), 1)
        self.assertIn("CI is failing on", again.pop().read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
