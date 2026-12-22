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
    "herdr --session x pane run p ls",
    "herdr --session=x pane send-text p t",
    "herdr --machine m pane send-keys p enter",
    "herdr --session x agent prompt a t",
    "herdr --session x agent send-keys a enter",
    "herdr --session x agent start a",
    "herdr agent --session x prompt a t",
    "herdr agent prompt a t --session x",
    "herdr agent start a --session x",
    "herdr --session x terminal session control t",
    "herdr pane --session x send-text p t",
    "herdr terminal --session x session control t",
    "herdr terminal session --session x control t",
    "env A=1 herdr --session x pane run p ls",
    "printf '%s' t | herdr --session x terminal session control t",
)
READS = (
    "herdr pane list",
    "herdr --session x pane list",
    "herdr --session x agent read a",
    "herdr --session x terminal session observe t",
    "herdr pane --session x read p",
    "herdr terminal --session x session observe t",
)


class HerdrFlags(unittest.TestCase):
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
