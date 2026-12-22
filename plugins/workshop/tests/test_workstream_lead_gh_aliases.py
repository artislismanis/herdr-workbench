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

WRITES = ("gh repo autolink new KEY- https://example.invalid/<num>", "gh -R o/r repo autolink new KEY- https://example.invalid/<num>", "gh stack delete", "gh stack delete 5")
READS = ("gh repo autolink list", "gh repo autolink ls", "gh stack view")


class GhWriteAliases(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name) / "lead"
        with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, MADE]), mock.patch("workshop.tools.run"):
            Tools().open_workstream_lead(home, "Brief.", [], [], "Lead x")
        self.denies = [json.loads((home / ".claude" / name).read_text())["permissions"]["deny"] for name in ("settings.local.json", "settings.flag.json")]

    def test_the_aliases_that_write_are_refused(self):
        for deny in self.denies:
            self.assertEqual([c for c in WRITES if not refused(deny, "Bash", c)], [])

    def test_the_reads_still_run(self):
        for deny in self.denies:
            self.assertEqual([c for c in READS if refused(deny, "Bash", c)], [])


if __name__ == "__main__":
    unittest.main()
