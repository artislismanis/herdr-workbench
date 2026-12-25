import isolation  # noqa: F401
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import doctor  # noqa: E402

LEAD = "lead-token-for-tests"


class LeadUntried(unittest.TestCase):
    def test_the_doctor_names_a_workflow_push_and_a_new_pr_as_unchecked(self):
        """A dry run to a probe branch proves neither a push under .github/workflows nor a new PR, so the doctor names both."""

        def call(argv, cwd=None, token="", stdin=""):
            return subprocess.CompletedProcess(argv, 0, "HTTP/2.0 200 OK\ngithub-authentication-token-expiration: 2999-01-01 00:00:00 UTC\n", "")

        with mock.patch("workshop.doctor.github_repo", return_value="o/r"), mock.patch("workshop.doctor._call", side_effect=call), mock.patch("workshop.doctor.git_uses_token", return_value=doctor.Result("r git uses the Principal token", True)):
            found = list(doctor.lead_token_checks("r", Path("/r"), LEAD))
        said = " ".join(f"{r.name} {r.note} {r.detail}" for r in found).lower()
        self.assertIn("workflow", said, f"no Principal token result names the push under .github/workflows: {found}")
        self.assertRegex(said, r"\b(prs?|pull requests?)\b", f"no Principal token result names opening a PR: {found}")


if __name__ == "__main__":
    unittest.main()
