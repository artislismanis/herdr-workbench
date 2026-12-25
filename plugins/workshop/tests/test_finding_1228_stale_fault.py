import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_install_machine_fault import JIRA, RED, TOKEN, Machine  # noqa: E402
from workshop import updates  # noqa: E402


class StaleFault(Machine):
    """`workshop focus` gives no fault that is over, and promises no retry the tick won't make."""

    def waiting(self):
        self.broken(TOKEN)
        self.merge()
        self.tick()

    def test_a_fault_that_is_over_is_not_given_while_a_check_holds_the_commit(self):
        self.waiting()
        self.well()
        self.fake.commit_checks.return_value = RED
        self.tick()
        (line,) = self.line()
        self.assertNotIn(TOKEN, line)

    def test_no_retry_is_promised_for_a_commit_pulled_by_hand(self):
        self.waiting()
        self.well()
        self.git(self.clone, "pull", "-q", "--ff-only")
        self.tick()
        (line,) = self.line()
        self.assertNotIn("tick will try again", line)

    def test_the_same_fault_back_in_another_order_leaves_the_line_as_it_was(self):
        self.broken(TOKEN, JIRA)
        self.merge()
        self.tick()
        before = self.line()
        self.well()
        real = updates.doctor_faults

        def back_after(checkout):
            found = real(checkout)
            self.broken(JIRA, TOKEN)
            return found

        with mock.patch.object(updates, "doctor_faults", side_effect=back_after):
            self.tick()
        self.assertEqual(self.line(), before)


if __name__ == "__main__":
    unittest.main()
