"""A plain number in the text of a decision names no work item."""

import isolation  # noqa: F401
import unittest

import test_land


class NumberInADecision(test_land.Lands):
    def test_a_count_in_another_stop_holds_nothing(self):
        self.change(key="3")
        old = self.engine.store.load("repo", "DE-1")
        old.pr = ""
        self.engine.save(old)
        self.other("DE-7", pr="", stands="stop", reason="qa failed after 3 rounds.")
        self.assertEqual(self.tick(), [(test_land.URL, "a1")])


for name in [name for name in dir(test_land.Lands) if name.startswith("test_")]:
    setattr(NumberInADecision, name, None)  # its tests run in test_land.py


if __name__ == "__main__":
    unittest.main()
