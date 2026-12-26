"""Your own edit stays where you answer a read-only step whose agent has gone."""

import isolation  # noqa: F401
import unittest

from fakes import Case


class YourEditStaysAfterAnAnswer(Case):
    def test_an_edit_you_made_before_answering_is_not_put_back(self):
        run = self.to_verify()
        self.assertEqual((run.current["id"], run.stands), ("ai-review", "working"), run.reason)
        (self.kept() / "ask.md").write_text("Ask: Which one?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait", run.reason)
        self.tools.statuses[run.step_agent] = "gone"
        self.tools.changed = [" M yours.py"]
        run = self.engine.answer(run, "The first. I fixed a line too.")
        self.assertEqual((self.tools.changed, getattr(self.tools, "discarded", [])), ([" M yours.py"], []), run.reason)


if __name__ == "__main__":
    unittest.main()
