import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import workshop.engine  # noqa: E402,F401
from test_board_keys import Keys  # noqa: E402
from board_fakes import run  # noqa: E402

FIRST = "Ask: Store widgets in the existing table?\nWhy now: Only one table exists.\nOption 1: Use the existing table.\nOption 2: Add a new table.\nRecommendation: 1, nothing else reads it.\n"
SECOND = "Ask: Keep the old API?\nWhy now: One client calls it.\nOption 1: Keep it.\nOption 2: Remove it.\nRecommendation: 1, a client needs it.\n"


class LeadSeries(Keys):
    def test_a_lead_card_never_changes_what_a_series_of_answers_sends(self):
        reason = "Dev asks: " + FIRST + SECOND
        sharp = FIRST.replace("Store widgets in the existing table?", "Drop the old tables too?") + SECOND.replace("Keep the old API?", "Break every client today?")
        found = run("1", "waiting", reason=reason, step=0)
        found.pipeline = {"name": "x", "steps": [{"id": "plan", "kind": "agent"}]}
        self.store.save(found)
        (self.store.files(found) / "lead.json").write_text(json.dumps({"question": reason, "answer": "", "rule": "", "suggest": "", "card": sharp}), encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        self.assertEqual(self.board.asking.question, "1 of 2: Drop the old tables too?")
        self.board.press(10)
        self.assertEqual(self.sent(), ("retry", "r/1", "Store widgets in the existing table? Use the existing table.\nKeep the old API? Keep it."))


if __name__ == "__main__":
    unittest.main()
