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

from workshop.tools import Tools, agent_settings  # noqa: E402

SPACES = {"result": {"workspaces": [{"workspace_id": "w2", "label": "workshop"}]}}
TABS = {"result": {"tabs": []}}
MADE = {"result": {"root_pane": {"pane_id": "w2:p5"}}}

WRITES = ("gh api repos/o/r/pulls/1/merge -iXPUT", "gh api -iX DELETE repos/o/r/git/refs/heads/x", "gh api repos/o/r/issues/1/comments -if body=x", "gh api -iF title=x repos/o/r/issues", "gh api repos/o/r/issues -iif title=x", "gh api repos/o/r/pulls/1/merge -iiXPUT", "gh api -iiiiXPUT repos/o/r/pulls/1/merge", "gh -iXPUT api repos/o/r/pulls/1/merge", "gh -iiXDELETE api repos/o/r/git/refs/heads/x")
PRINTS = ("gh auth status -aat", "gh auth -aat status", "gh -aat auth status", "gh auth status -ah github.com")
READS = ("gh api repos/o/r/pulls", "gh api -i repos/o/r/pulls", "gh api repos/o/r/pulls --include")
STATUS = ("gh auth status", "gh auth status -a", "gh auth status --active", "gh auth status --template x", "gh pr view 5 --json title -t x")


class GhClusters(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        stream, tab = Path(folder.name) / "stream", Path(folder.name) / "tab"
        with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run"):
            with mock.patch("workshop.tools.run_json", side_effect=[SPACES, MADE]):
                Tools().open_workstream_lead(stream, "Brief.", [], [], "Lead x")
            with mock.patch("workshop.tools.run_json", side_effect=[SPACES, TABS, MADE]):
                Tools().open_lead(tab)
        names = ("settings.local.json", "settings.flag.json")
        files = {f"{home.name}/{name}": json.loads((home / ".claude" / name).read_text()) for home in (stream, tab) for name in names}
        self.all = {key: found["permissions"]["deny"] for key, found in files.items()} | {"run agent": agent_settings()["permissions"]["deny"]}
        self.stream = [self.all[f"stream/{name}"] for name in names]

    def test_a_grouped_flag_does_not_write(self):
        for name, deny in self.all.items():
            with self.subTest(name):
                self.assertEqual([c for c in WRITES if not refused(deny, "Bash", c)], [])

    def test_a_grouped_flag_does_not_print_the_token(self):
        for deny in self.stream:
            self.assertEqual([c for c in PRINTS if not refused(deny, "Bash", c)], [])

    def test_the_reads_still_run(self):
        for name, deny in self.all.items():
            with self.subTest(name):
                self.assertEqual([c for c in READS if refused(deny, "Bash", c)], [])
        for deny in self.stream:
            self.assertEqual([c for c in STATUS if refused(deny, "Bash", c)], [])


if __name__ == "__main__":
    unittest.main()
