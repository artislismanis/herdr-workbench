"""A ticket that waits to be read again says what is wrong with it today."""

import isolation  # noqa: F401
import contextlib
import unittest

import test_rating
from workshop.engine import Park
from workshop.launch import rate
from workshop.shell import ToolError


class StaleReason(unittest.TestCase):
    CFG = test_rating.Rating.CFG
    setUp = test_rating.Rating.setUp
    start = test_rating.Rating.start
    unrated = test_rating.Rating.unrated

    def test_a_removed_label_is_not_still_asked_for(self):
        self.engine.tools.claude.side_effect = ToolError("claude is down")
        for held in ([], ["size-s", "size-m"], ["size-s"]):
            self.held = held
            with contextlib.suppress(Park):
                rate(self.engine, self.CFG, "r", "7", patient=True)
        self.assertNotIn("two size labels", self.unrated()["r/7"]["why"])


if __name__ == "__main__":
    unittest.main()
