import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_card import GOOD, Sending  # noqa: E402


class SecondAsk(Sending):
    def test_a_broken_ask_goes_back_again_after_an_earlier_one_was_answered(self):
        run = self.engine.advance(self.asked("Which one?\n"))
        self.assertEqual(run.status, "running")
        ask = self.engine.store.files(run) / "ask.md"
        ask.write_text(GOOD)
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "waiting")
        run = self.engine.answer(run, "go")
        ask.write_text("Another plain question?\n")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.status, "running")
        self.assertIn("breaks these limits", self.tools.prompts[-1][1])


if __name__ == "__main__":
    unittest.main()
