"""A card whose yes accepts hooks says so."""

import isolation  # noqa: F401
import unittest

from test_protected_edit import SETTINGS, Edits, diff, edit
from workshop.boardview import edit_card


class HooksOnCard(Edits):
    def test_the_card_says_a_yes_accepts_the_hooks_in_the_diff(self):
        run = self.ask(edit(diff(SETTINGS, "{}", '{"hooks": {"Stop": ["x"]}}'), SETTINGS))
        self.assertEqual(run.status, "waiting")
        self.assertTrue([line for line in edit_card(run) if "accept" in line.lower() and "hook" in line.lower()], edit_card(run))


if __name__ == "__main__":
    unittest.main()
