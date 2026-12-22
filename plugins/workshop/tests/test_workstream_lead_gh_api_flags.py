import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_own_folders import refused  # noqa: E402

from workshop.tools import Tools  # noqa: E402

SPACES = {"result": {"workspaces": [{"workspace_id": "w2", "label": "workshop"}]}}
MADE = {"result": {"root_pane": {"pane_id": "w2:p5"}}}

WRITES = ("gh -X POST api repos/o/r/merges", "gh --method=POST api repos/o/r/merges", "gh -f body=x api repos/o/r/issues/1/comments", "gh -F body=x api repos/o/r/issues/1/comments",
          "gh --field body=x api repos/o/r/issues/1/comments", "gh --raw-field=body=x api repos/o/r/issues/1/comments", "gh --input=body.json api repos/o/r/issues", "gh --silent=true api -X DELETE repos/o/r/git/refs/heads/x")
READS = ("gh api repos/o/r/pulls/5", "gh api repos/o/r/pulls/5 --jq .state")


class GhApiFlags(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name) / "lead"
        with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, MADE]), mock.patch("workshop.tools.run"):
            Tools().open_workstream_lead(home, "Brief.", [], [], "Lead x")
        self.denies = [json.loads((home / ".claude" / name).read_text())["permissions"]["deny"] for name in ("settings.local.json", "settings.flag.json")]

    def test_a_flag_before_api_does_not_get_round_a_refusal(self):
        for deny in self.denies:
            self.assertEqual([c for c in WRITES if not refused(deny, "Bash", c)], [])

    def test_the_reads_still_run(self):
        for deny in self.denies:
            self.assertEqual([c for c in READS if refused(deny, "Bash", c)], [])


if __name__ == "__main__":
    unittest.main()
