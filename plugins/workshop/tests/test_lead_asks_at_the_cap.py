import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_lead_never_builds import section  # noqa: E402
from workshop.tools import lead_brief  # noqa: E402


class LeadTab(unittest.TestCase):
    def test_a_start_past_the_open_pr_cap_is_asked_first(self):
        for work_items in ("", "[ai]"):
            with self.subTest(work_items=work_items):
                lines = [line for line in section(lead_brief(work_items), "Drive delivery", "##").splitlines() if "max_open_prs" in line]
                self.assertTrue(lines)
                for line in lines:
                    self.assertRegex(line.lower(), r"\bask")


if __name__ == "__main__":
    unittest.main()
