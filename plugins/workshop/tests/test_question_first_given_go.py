"""A fix you gave your go on still takes `a`, so the right side lists no options of another run on its PR."""

import isolation  # noqa: F401
import re
import unittest

from board_acceptance_world import World, url
from workshop.engine_base import MERGES, MERGING

WIDE = 169
ASK = "Ask: Which way for CI?\nWhy now: It is due.\nOption 1: Take the first way.\nRecommendation: 1, it is tested.\n"


class GivenGo(World):
    def test_the_right_side_lists_no_options_of_another_run(self):
        fix = self.add("ci-7", status="waiting", reason="ci asks: " + ASK, fixing=True, pr=url(7))
        self.add("reply-7", status="parked", reason="The reply broke.", replying=True, pr=url(7))
        self.pr(7, mine=True, state="open")
        (self.store.files(fix) / MERGES).write_text(url(8) + "\n", encoding="utf-8")
        self.store.write(MERGING, {url(8): {"run": "r/ci-7"}})
        board = self.board()
        board.picked = ("#pr", url(7))
        shown = "\n".join(line.text.rstrip() for line in board.panel(WIDE))
        board.press(ord("a"), WIDE)
        self.assertEqual(board.asking.question, "Which way for CI?")
        for text in re.findall(r"^[› ] \d+\. (.+)$", shown, re.MULTILINE):
            self.assertTrue(any(label.startswith(text) for label, _, _ in board.asking.options), text)


del World  # or its own tests would run here too


if __name__ == "__main__":
    unittest.main()
