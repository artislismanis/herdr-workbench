import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_board_keys import Keys  # noqa: E402
from board_fakes import joined  # noqa: E402


class PlainStopWithARecommendationInItsReport(Keys):
    def test_a_plain_gate_stop_gets_no_note_about_a_card(self):
        found = self.at_gate()
        (self.store.files(found) / "tasks.md").write_text("Add the flag in main.\n\n## Handover\n\n- It adds a flag.\n\nRecommendation: approve\n\nVERDICT: READY\n", encoding="utf-8")
        self.board.press(ord("a"))
        self.assertNotIn("parse", joined(self.board.note(100)))


if __name__ == "__main__":
    unittest.main()
