import isolation  # noqa: F401
import unittest

import workshop.engine  # noqa: F401
import test_board_keys
from board_fakes import run


class ReportLines(unittest.TestCase):
    setUp = test_board_keys.Keys.setUp

    def test_a_stop_whose_report_has_a_why_line_shows_the_card(self):
        found = run("1", "parked", step=1, reason="The verify step failed.")
        self.store.save(found)
        (self.store.files(found) / f"{found.current['id']}.md").write_text("# Verify\n\n- Why: the fixture moved.\n", encoding="utf-8")
        self.board.seen = None
        self.board.reload()
        self.board.press(ord("a"))
        labels = [label.split(": ")[0] for label, _, _ in self.board.asking.options]
        self.assertIn("Drop it", labels)
        self.assertTrue(self.board.asking.recommended)
        self.assertTrue(any(line.startswith("Why now:") for line in self.board.asking.context), self.board.asking.context)


if __name__ == "__main__":
    unittest.main()
