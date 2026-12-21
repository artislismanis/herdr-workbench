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

ACTS = ("gh stack merge 5 --yes", "gh stack submit --auto", "gh stack push", "gh stack sync", "gh pr new --fill", "gh pr update-branch 5", "gh pr reopen 5", "gh pr revert 5", "gh issue reopen 5", "gh issue transfer 5 o/r", "gh release create v1", "gh run cancel 5", "gh workflow disable ci.yml", "gh secret set X -b y", "gh repo edit --visibility public")
READS = ("gh stack view", "gh pr view 5", "gh pr checks 5", "gh issue view 5", "gh run view 5", "gh release view v1", "gh workflow view ci.yml")


class GhWrites(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name) / "lead"
        with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, MADE]), mock.patch("workshop.tools.run"):
            Tools().open_workstream_lead(home, "Brief.", [], [], "Lead x")
        self.denies = [json.loads((home / ".claude" / name).read_text())["permissions"]["deny"] for name in ("settings.local.json", "settings.flag.json")]

    def test_the_writes_are_refused(self):
        for deny in self.denies:
            self.assertEqual([c for c in ACTS if not refused(deny, "Bash", c)], [])

    def test_the_reads_still_run(self):
        for deny in self.denies:
            self.assertEqual([c for c in READS if refused(deny, "Bash", c)], [])


if __name__ == "__main__":
    unittest.main()
