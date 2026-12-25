"""Two runs on one PR both wait, so the right side and `a` must be about the same one."""

import isolation  # noqa: F401
import unittest

from board_acceptance_world import World, url

WIDE = 169
ASK = "Ask: Which way for CI?\nWhy now: It is due.\nOption 1: Take the first way.\nOption 2: Take the second way.\nRecommendation: 2, it is tested.\n"


class TwoRuns(World):
    def test_a_opens_the_card_of_the_question_on_the_right(self):
        self.add("ci-7", status="waiting", reason="ci asks: " + ASK, fixing=True, pr=url(7))
        self.add("reply-7", status="parked", reason="The reply broke.", replying=True, pr=url(7))
        self.pr(7, mine=True, state="open")
        board = self.board()
        board.picked = ("#pr", url(7))
        shown = board.panel(WIDE)[0].text
        board.press(ord("a"), WIDE)
        self.assertIn(board.asking.question, shown)


del World  # or its own tests would run here too


if __name__ == "__main__":
    unittest.main()
