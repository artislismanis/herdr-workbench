import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import doctor  # noqa: E402

LEAD = "lead-token-for-tests"


class LeadPush(unittest.TestCase):
    def test_a_push_over_ssh_is_not_a_clean_pass_for_the_lead_token(self):
        """Over SSH the dry run pushes with your key, so a pass proves nothing about the Principal token."""
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        subprocess.run(["git", "-C", str(work), "remote", "add", "origin", "git@github.com:o/r.git"], check=True)
        real = doctor._call

        def call(argv, cwd=None, token="", stdin=""):
            if argv[:2] == ["gh", "api"]:
                return subprocess.CompletedProcess(argv, 0, "HTTP/2.0 200 OK\ngithub-authentication-token-expiration: 2999-01-01 00:00:00 UTC\n", "")
            if argv[:2] == ["git", "push"]:
                return subprocess.CompletedProcess(argv, 0, "", "")  # your SSH key can push
            return real(argv, cwd, token, stdin)

        with mock.patch("workshop.doctor.github_repo", return_value="o/r"), mock.patch("workshop.doctor._call", side_effect=call):
            found = list(doctor.lead_token_checks("r", work, LEAD))
        self.assertTrue(any(not r.ok or "warning" in r.note for r in found), f"every Principal token check passed with no warning: {found}")

    def test_a_repo_with_no_github_origin_fails_the_lead_checks(self):
        with mock.patch("workshop.doctor.github_repo", return_value=None):
            found = list(doctor.lead_token_checks("r", Path(tempfile.mkdtemp()), LEAD))
        self.assertEqual([(r.name, r.ok) for r in found], [("r Principal token reads", False)])


if __name__ == "__main__":
    unittest.main()
