import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_tools_launch import blocks, flag_file, launch_profile, repo  # noqa: E402
from workshop.tools import Tools, clean_env, token_env  # noqa: E402

LEAD = "lead-token-for-tests"


class LeadTokenNotInherited(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ, {"GH_TOKEN": LEAD, "GITHUB_TOKEN": LEAD})
        patch.start()
        self.addCleanup(patch.stop)

    def test_clean_env_drops_both_names_and_keeps_the_rest(self):
        env = clean_env({"BRANCH": "b"})
        self.assertNotIn("GH_TOKEN", env)
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertEqual(env["BRANCH"], "b")
        self.assertIn("PATH", env)

    def test_a_token_given_here_stays(self):
        self.assertEqual(clean_env(token_env("own"))["GH_TOKEN"], "own")

    def test_an_agent_start_with_no_token_of_its_own_gets_no_lead_token(self):
        work = repo()
        launch = launch_profile(blocks()["tasks"], work, skills=False)
        with mock.patch("workshop.tools.run") as called:
            called.side_effect = lambda *a, **k: str(work / ".git") if a[0] == "git" else ""
            Tools().start_agent("a", "p1", Path("/runs/x"), work=work, launch=launch, flag=flag_file())
        start = next(c for c in called.call_args_list if c.args[0] == "herdr")
        self.assertNotIn("GH_TOKEN", start.kwargs["env"])
        self.assertNotIn("GITHUB_TOKEN", start.kwargs["env"])

    def test_a_repo_command_and_a_ci_command_get_no_lead_token(self):
        work = Path("/tmp")
        with mock.patch("workshop.tools.subprocess.Popen") as popen:
            popen.return_value.pid = 1
            Tools().start_command("true", work, work / "o", work / "f")
        self.assertEqual(popen.call_args_list[0].args[0][-1], "-u GH_TOKEN -u GITHUB_TOKEN")
        with mock.patch("workshop.tools.subprocess.run") as ran:
            ran.return_value.stdout = ran.return_value.stderr = ""
            Tools().ci_status("true", work, "b")
        self.assertNotIn("GITHUB_TOKEN", ran.call_args.kwargs["env"])

    def test_a_claude_call_with_no_token_of_its_own_gets_no_lead_token(self):
        with mock.patch("workshop.tools.subprocess.run") as ran:
            ran.return_value.stdout = '{"result": "", "usage": {}}'
            Tools().claude("p", "haiku", [])
        self.assertNotIn("GH_TOKEN", ran.call_args.kwargs["env"])


if __name__ == "__main__":
    unittest.main()
