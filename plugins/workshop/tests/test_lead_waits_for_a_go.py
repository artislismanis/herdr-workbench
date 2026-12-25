import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_lead_never_builds import section  # noqa: E402
from workshop.tools import lead_brief  # noqa: E402


class LeadTab(unittest.TestCase):
    def test_a_conflict_fix_waits_for_a_go_as_a_gate_does(self):
        for work_items in ("", "[ai]"):
            with self.subTest(work_items=work_items):
                lines = [line for line in section(lead_brief(work_items), "Drive delivery", "##").lower().splitlines() if "gate" in line]
                self.assertTrue(lines)
                for line in lines:
                    self.assertIn("conflict fix", line)


if __name__ == "__main__":
    unittest.main()
