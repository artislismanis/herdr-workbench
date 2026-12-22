import isolation  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_own_folders import refused

from workshop.tools import Tools

SPACES = {"result": {"workspaces": [{"workspace_id": "w2", "label": "workshop"}]}}
MADE = {"result": {"root_pane": {"pane_id": "w2:p5"}}}

ACTS = (
    "herdr terminal session control term_1",
    "herdr terminal session control term_1 --takeover",
    "printf '%s' x | herdr terminal session control term_1",
    "env A=1 herdr terminal session control term_1",
)
READS = ("herdr terminal session observe term_1", "herdr pane list", "herdr agent read x")


class HerdrTerminal(unittest.TestCase):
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
