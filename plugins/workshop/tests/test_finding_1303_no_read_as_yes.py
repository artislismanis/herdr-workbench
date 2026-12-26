"""The exact words of a no never say the yes they look like, through `decide` or typed in the question box: docs/reference/commands.md, Answering a stop."""

import isolation  # noqa: F401
import unittest

import test_lead_box
import test_send_to
from test_retry_hooks_person import TERMINAL


class ByDecide(test_send_to.Sends):
    def test_the_exact_words_of_a_no_send_the_plan_back(self):
        for no in ("Fix the total now?", "fix the total now.", "Start building."):
            with self.subTest(no):
                self.setUp()
                self.at("approve", "wait", "gated", reason="Accept it?")
                card = test_send_to.CARD.format("the total", "Built on: 1\n").replace("Keep the total, look again.", no)
                (self.kept() / "tasks.md").write_text(f"## Decision\n\n{card}\nVERDICT: READY\n", encoding="utf-8")
                code, _, err = self.run_main("decide", self.number(), no, **TERMINAL)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.engine.store.find("repo/DE-1").current["id"], "tasks")


class ByBox(test_lead_box.Gates):
    def test_the_exact_words_of_a_no_are_never_saved_as_a_yes(self):
        for yes, no in (("Drop the table", "Drop the table?"), ("Do X", "do x."), ("Use the old one. Quick.", "Accept it.")):
            with self.subTest(no):
                self.gate()
                self.report(test_lead_box.TWO.replace("Use the old one. Quick, but mixed.", yes).replace("Add a table. Clean, but slower.", no).replace("Recommendation: 2", "Built on: 1\nRecommendation: 1"))
                self.assertNotIn("`workshop approve", self.click(self.told("r/1", "Go"), no))


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(ByDecide, name, None)  # its tests run in test_send_to.py
for name in [name for name in dir(test_lead_box.Gates) if name.startswith("test_")]:
    setattr(ByBox, name, None)  # its tests run in test_lead_box.py


if __name__ == "__main__":
    unittest.main()
