"""Agents are refused `gh issue create` and `edit`. The Principal alone keeps them."""

import isolation  # noqa: F401
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_own_folders import refused  # noqa: E402
from workshop import tools  # noqa: E402
from workshop.tools import DENY, Tools, agent_settings, keep_on_resume  # noqa: E402

WRITES = ("gh issue create --title x", "gh issue new --title x", "gh issue edit 5 --body x")


def deny_of(settings: dict) -> list[str]:
    return settings["permissions"]["deny"]


class Agents(unittest.TestCase):
    def test_every_start_refuses_the_three(self):
        for settings in (agent_settings(), agent_settings(Path("/w"), base="main"), agent_settings(Path("/w"), ["slack"])):
            for command in WRITES:
                self.assertTrue(refused(deny_of(settings), "Bash", command), command)

    def test_a_resume_refuses_them_after_a_file_from_before(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        old = json.dumps({"permissions": {"deny": [*DENY, "mcp__*"]}})
        kept = json.loads(keep_on_resume(work, "", "", old))
        for command in WRITES:
            self.assertTrue(refused(deny_of(kept), "Bash", command), command)

    def test_a_step_naming_a_connector_still_gets_it_after_a_file_from_before(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        old = json.dumps({"permissions": {"deny": [*DENY, "mcp__*"]}})
        kept = json.loads(keep_on_resume(work, "", "", old, ["local"]))
        self.assertNotIn("mcp__*", deny_of(kept))

    def test_reads_and_follow_ups_stay_open(self):
        deny = deny_of(agent_settings(Path("/w"), base="main"))
        for command in ("gh issue view 5", "gh issue list", "gh pr create --draft", "workshop follow-up r-1 f.md", "grep -rn 'gh issue create' docs"):
            self.assertEqual(refused(deny, "Bash", command), [], command)

    def test_allow_lifts_the_one_rule_it_names(self):
        with mock.patch.object(tools, "AGENT_ALLOW", ["gh issue create"]):
            deny = deny_of(agent_settings())
        self.assertEqual(refused(deny, "Bash", "gh issue create --title x"), [])
        self.assertTrue(refused(deny, "Bash", "gh issue edit 5 --body x"))
        self.assertTrue(refused(deny, "Bash", "gh issue comment 5"))


class LeadTab(unittest.TestCase):
    SPACES = {"result": {"workspaces": [{"workspace_id": "w2", "label": "workshop"}]}}

    def test_the_lead_tab_keeps_the_three_and_the_other_rules(self):
        tabs = {"result": {"tabs": []}}
        made = {"result": {"root_pane": {"pane_id": "w2:p5"}}}
        with tempfile.TemporaryDirectory() as folder:
            lead = Path(folder) / "lead"
            with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[self.SPACES, tabs, made]), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.Path.home", return_value=Path(folder)):
                Tools().open_lead(lead)
            kept = json.loads((lead / ".claude" / "settings.local.json").read_text())
            flag = json.loads(Path(shlex.split(called.call_args.args[4])[2]).read_text())
        for settings in (kept, flag):
            deny = deny_of(settings)
            for command in WRITES:
                self.assertEqual(refused(deny, "Bash", command), [], command)
            for command in ("gh issue comment 5", "gh issue close 5", "gh issue delete 5"):
                self.assertTrue(refused(deny, "Bash", command), command)


if __name__ == "__main__":
    unittest.main()
