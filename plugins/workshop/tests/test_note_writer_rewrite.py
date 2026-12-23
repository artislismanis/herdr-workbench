"""A second changed done line leaves the test writer at work: features/note.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_note import NEW, Noted  # noqa: E402


class SecondLine(Noted):
    def test_a_second_changed_line_leaves_the_test_writer_at_work(self):
        self.to_implement()
        self.leave("--done-line", "1", NEW)
        self.assertEqual(self.at(), ("running", "acceptance-tests"))
        run = self.leave("--done-line", "2", NEW)
        self.assertEqual(self.at(), ("running", "acceptance-tests"), run.reason)


if __name__ == "__main__":
    unittest.main()
