"""An open work item the saved backlog doesn't list keeps its question on the queue: features/gate_pick.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_gate_pick_queue import Planning  # noqa: E402


class Unlisted(Planning):
    def newest_200(self):
        """A poll of a repo with more open issues than GitHub's list is read for, so work item 7 isn't in it."""
        self.clock += 60
        items = [{"key": str(key), "title": "Newer", "url": "", "column": "new"} for key in range(1000, 1200)]
        self.engine.store.write("board.json", {"repos": {"r": {"polled_at": self.clock, "error": "", "items": items}}})

    def test_the_question_stays_for_a_work_item_the_list_never_held(self):
        self.newest_200()
        self.picked()
        self.assertEqual(len(self.questions()), 1)
        self.newest_200()
        self.assertEqual([one.ref for one in self.questions()], ["r/7"], "the work item is open and not queued")
        self.assertEqual((self.work_items.ready(), self.work_items.is_closed), ([], False))


if __name__ == "__main__":
    unittest.main()
