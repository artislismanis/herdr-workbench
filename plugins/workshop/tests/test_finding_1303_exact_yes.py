"""The label of the yes of a gate, typed letter for letter, is that yes, whatever else the card offers: docs/reference/commands.md, Answering a stop."""

import isolation  # noqa: F401
import unittest

import test_send_to
from test_retry_hooks_person import TERMINAL


class ExactYes(test_send_to.Sends):
    def gate(self, no):
        """A plan gate whose yes is `Start building`, with a card whose second option is this no."""
        self.setUp()
        self.at("approve", "wait", "gated", reason="Accept it?")
        card = test_send_to.CARD.format("the total", "Built on: 1\n").replace("Keep the total, look again.", no)
        (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")

    def test_the_exact_label_of_the_yes_approves(self):
        for no in ("Start building.", "start building", "Start building?"):
            with self.subTest(no):
                self.gate(no)
                code, _, err = self.run_main("approve", "repo/DE-1", "Start building", **TERMINAL)
                self.assertEqual(code, 0, err)
                self.assertNotEqual(self.engine.store.find("repo/DE-1").stands, "wait")

    def test_the_exact_words_of_the_no_still_approve_nothing(self):
        for no in ("Start building.", "start building", "Start building?", "Start building"):
            with self.subTest(no):
                self.gate(no)
                code, _, err = self.run_main("approve", "repo/DE-1", no, **TERMINAL)
                self.assertEqual((code, self.engine.store.find("repo/DE-1").stands), (1, "wait"), err)


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(ExactYes, name, None)  # its tests run in test_send_to.py


if __name__ == "__main__":
    unittest.main()
