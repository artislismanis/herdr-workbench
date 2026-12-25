import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_lead_never_builds import section  # noqa: E402
from workshop.tools import lead_brief  # noqa: E402


class LeadTab(unittest.TestCase):
    def test_a_stop_the_lead_can_clear_is_not_handed_to_the_person(self):
        for work_items in ("", "[ai]"):
            with self.subTest(work_items=work_items):
                job = section(lead_brief(work_items), "Drive delivery", "##").lower()
                self.assertTrue(job)
                self.assertNotIn("for any other block", job)

    def test_it_holds_a_stop_that_waits_on_the_person(self):
        brief = lead_brief("")
        self.assertIn("workshop hold <repo>/<key>", section(brief, "Decisions", "##"))
        self.assertIn("Ask the person first where the run is high-risk and at the cap", section(brief, "Drive delivery", "##"))
        self.assertIn("A high-risk run stopped at the cap of `ai-review` is the person's call. Ask them", section(brief, "How to help", "##"))


if __name__ == "__main__":
    unittest.main()
