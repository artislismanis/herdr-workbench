"""A run saved with no code, waiting on a question after a denied command, keeps the card its text gives."""

import isolation  # noqa: F401
import unittest

from fakes import Case
from workshop import lead, stopcards
from workshop.engine_base import refused_note


class NoCodeDeniedCard(Case):
    def test_the_card_still_says_a_yes_wont_lift_the_denial(self):
        run = self.start()
        run.status, run.reason = "waiting", "tasks asks: Which API?" + refused_note(["git push"], "/w")
        run.reason_code = ""  # as a file from before the codes holds it
        self.engine.save(run)
        run = self.engine.store.load(run.repo, run.key)
        self.assertEqual(run.reason_code, "unknown")
        self.assertEqual(lead.question(run), "")
        self.assertIn("yes won't lift that", " ".join(stopcards.cards(self.engine, run)[0].context))


if __name__ == "__main__":
    unittest.main()
