import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402


class TrustBlockedNote(Case):
    def test_a_note_for_an_agent_stuck_at_the_trust_prompt_queues(self):
        run = self.start()
        run.status, run.phase, run.reason = "parked", "", "Blocked at the trust prompt."
        self.engine.save(run)
        self.engine.full = lambda: True
        self.tools.statuses[run.agent] = "blocked"
        self.tools.screens[run.pane] = "Do you trust the files in this folder? 1. Yes, I trust this folder"
        started = len(self.tools.started)
        run = self.engine.retry(run, "Go on")
        self.assertEqual((bool(run.queued_at), self.tools.started[started:]), (True, []))


if __name__ == "__main__":
    unittest.main()
