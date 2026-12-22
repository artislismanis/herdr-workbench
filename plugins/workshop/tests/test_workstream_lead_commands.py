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

from workshop import features  # noqa: E402
from workshop.__main__ import COMMANDS  # noqa: E402
from workshop.pipeline import ACTING  # noqa: E402
from workshop.tools import Tools  # noqa: E402

SPACES = {"result": {"workspaces": [{"workspace_id": "w2", "label": "workshop"}]}}
MADE = {"result": {"root_pane": {"pane_id": "w2:p5"}}}

REFUSED = ("follow-up", "tick", "advance", "reset-auto", "ci", "size", "sample", "refresh", "doctor", "lead", "pr-context", "open-board", "session-token")
RUN = ("status", "needs-you", "explain", "list", "answers", "stats", "board", "acting-guard", "help", "events")


class Commands(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name) / "lead"
        with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, MADE]), mock.patch("workshop.tools.run"):
            Tools().open_workstream_lead(home, "Brief.", [], [], "Lead x")
        self.denies = [json.loads((home / ".claude" / name).read_text())["permissions"]["deny"] for name in ("settings.local.json", "settings.flag.json")]

    def test_each_command_that_does_not_act_is_on_a_list(self):
        added = features.gather("COMMANDS", COMMANDS, "__main__.py")
        unlisted = {name for name, one in added.items() if not one.reads}
        self.assertEqual(sorted(REFUSED + RUN), sorted({*COMMANDS, *unlisted} - set(ACTING)))

    def test_what_starts_work_or_spends_is_refused(self):
        for deny in self.denies:
            self.assertEqual([c for c in REFUSED if not refused(deny, "Bash", f"workshop {c} x")], [])
            self.assertTrue(refused(deny, "Bash", "workshop stats --json --share"))

    def test_the_reads_still_run(self):
        for deny in self.denies:
            self.assertEqual([c for c in RUN if refused(deny, "Bash", f"workshop {c}")], [])


if __name__ == "__main__":
    unittest.main()
