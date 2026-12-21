"""A talk session in a run's worktree keeps the acting commands, while a run agent's flags still refuse them."""

import isolation  # noqa: F401
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_own_folders import refused  # noqa: E402
from workshop import tools  # noqa: E402
from workshop.tools import acting_rules, agent_settings, keep_on_resume  # noqa: E402


class TalkInWorktree(unittest.TestCase):
    def test_a_talk_in_the_worktree_can_retry_and_answer(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        talk = agent_settings(acting=False)["permissions"]["deny"]
        for before in (None, json.dumps({"permissions": {"deny": [*tools.DENY, *acting_rules()]}})):
            local = json.loads(keep_on_resume(work, "", "", before))["permissions"]["deny"]
            for command in ("workshop retry r/5", "workshop answer r/5 x"):
                self.assertEqual(refused(talk + local, "Bash", command), [], (before is not None, command))
        self.assertTrue(refused(agent_settings(work, base="main")["permissions"]["deny"], "Bash", "workshop retry r/5"))


if __name__ == "__main__":
    unittest.main()
