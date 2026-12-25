import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_lead_never_builds import section  # noqa: E402
from workshop.tools import lead_brief  # noqa: E402


class LeadTab(unittest.TestCase):
    def test_each_look_fills_spare_slots_and_reports_changes_alone(self):
        for work_items in ("", "[ai]"):
            job = section(lead_brief(work_items), "Drive delivery", "##").lower()
            for wanted in ("spare slot", "what changed"):
                with self.subTest(work_items=work_items, wanted=wanted):
                    self.assertIn(wanted, job)


if __name__ == "__main__":
    unittest.main()
