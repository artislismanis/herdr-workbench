"""A number typed in the box of a gate never settles it with another option than the one shown at that place: features/without_me.md."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_lead_box  # noqa: E402


class TypedNumber(unittest.TestCase):
    def test_a_typed_number_never_picks_an_option_shown_at_another_place(self):
        box = test_lead_box.Gates()
        self.addCleanup(box.doCleanups)
        box.setUp()
        box.gate(f"plan asks: {test_lead_box.TWO}")  # its card recommends option 2, so the box shows that one first
        shown = box.told("r/1", "Go")
        labels = [label for label, _ in shown[1][:2]]
        self.assertEqual(labels, ["Add a table", "Use the old one"])
        for typed, other in (("1", labels[1]), ("2", labels[0])):
            with self.subTest(typed=typed):
                self.assertNotIn(other, box.click(shown, typed).splitlines()[0])


if __name__ == "__main__":
    unittest.main()
