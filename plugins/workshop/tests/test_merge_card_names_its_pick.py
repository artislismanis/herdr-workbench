import isolation  # noqa: F401
import unittest

import test_board_stop_card as stops
from workshop.merging import asked_again


class MergeCardPick(unittest.TestCase):
    setUp = stops.Card.setUp
    stopped = stops.Card.stopped
    opened = stops.Card.opened

    def test_a_merge_card_says_which_option_it_recommends(self):
        found = self.stopped(status="waiting", offered=True)
        brief = asked_again(found, {"https://github.com/o/r/pull/9": "abcdef123"}, {}, [], [])
        self.stopped(status="waiting", reason=brief, offered=True)
        (self.store.files(found) / "merges.md").write_text("https://github.com/o/r/pull/9\n", encoding="utf-8")
        self.opened()
        said = next(line for line in self.board.asking.context if line.startswith("Recommendation:"))
        marked = any("(recommended)" in label for label, _, _ in self.board.asking.options)
        self.assertTrue(marked or "approve" in said.lower(), f"no option is named by {said!r} or marked on a row")


if __name__ == "__main__":
    unittest.main()
