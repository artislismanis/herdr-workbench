"""A stop for a person is no failed fix, so a retry after it sends the CI fix prompt."""

import isolation  # noqa: F401
import unittest

import test_engine_keeping as keeping


class RetryAfterACiFix(keeping.Case):
    writes_notes = keeping.TicketCi.writes_notes
    RED = keeping.TicketCi.RED
    start = keeping.TicketCi.start
    at_ci = keeping.TicketCi.at_ci
    later = keeping.TicketCi.later
    red_then_fixed = keeping.TicketCi.red_then_fixed

    def test_a_retry_after_one_fix_and_a_stop_sends_the_ci_fix_prompt(self):
        run = self.red_then_fixed(self.at_ci(), "VERDICT: FIXED\n")
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.current["id"], run.phase), ("ci", "pushed"))
        run = self.red_then_fixed(run, "VERDICT: NEEDS_YOU\n")
        self.assertEqual((run.status, run.current["id"]), ("parked", "implement"))
        folder = self.engine.store.files(run)
        sent = set(folder.glob("prompt-implement-*.md"))
        run = self.engine.retry(run)
        again = set(folder.glob("prompt-implement-*.md")) - sent
        self.assertEqual(len(again), 1)
        self.assertIn("CI is failing on", again.pop().read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
