"""No `fix-conflict` while another run works in the PR's checkout."""

import isolation  # noqa: F401
import unittest

from test_focus import IMPLEMENT, PR, World


class ClashLiveRun(World):
    def test_a_running_reply_holds_the_clash_line(self):
        self.health["mergeable"] = "CONFLICTING"
        self.pr_run()
        self.run_("reply-7", pr=PR, replying=True)
        self.assertEqual(self.said("clash"), "")

    def test_its_own_rework_holds_the_clash_line(self):
        self.health["mergeable"] = "CONFLICTING"
        self.pr_run(status="running", step=IMPLEMENT)
        self.assertEqual(self.said("clash"), "")


if __name__ == "__main__":
    unittest.main()
