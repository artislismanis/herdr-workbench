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

ACTS = ("gh stack merge 5 --yes", "gh stack submit --auto", "gh stack push", "gh stack sync", "gh pr new --fill", "gh pr update-branch 5", "gh pr reopen 5", "gh pr revert 5", "gh issue reopen 5", "gh issue transfer 5 o/r", "gh release create v1", "gh run cancel 5", "gh workflow disable ci.yml", "gh secret set X -b y", "gh repo edit --visibility public", "gh issue artifact new 5 n.md", "gh auth status -at", "gh auth status --json hosts --show-token", "gh --show-token=true auth status", "gh -t=true auth status", "gh --active=true -t=true auth status")
READS = ("gh stack view", "gh pr view 5", "gh pr checks 5", "gh issue view 5", "gh run view 5", "gh release view v1", "gh workflow view ci.yml",
         "gh pr -R o/r view 5 --json mergeable,mergeStateStatus", "gh -R o/r pr list", "gh run -R o/r view 5 --log", "gh project item-list 1", "gh repo deploy-key list", "gh auth status", "gh auth status --template x", "gh issue artifact list 5", "gh event subscription list", "gh pr view 5 --json title -t x", "gh -R o/r pr view 5 --json title -t x")
FLAGGED = ("gh pr -R o/r merge 5", "gh -R o/r pr merge 5", "gh pr --repo=o/r merge", "gh workflow -R o/r run ci.yml", "gh -R o/r release create v1", "gh secret -R o/r set X", "gh release -R o/r delete v1", "gh issue -R o/r create")
NOUNS = ('gh alias set m "pr merge"', "gh ssh-key add k.pub", "gh gist create n.md --public", "gh project item-edit --id 1", "gh repo deploy-key add k", "gh cache delete 1", "gh auth token", "gh cs delete", "gh ext install o/r", "gh agents create x", "gh -R o/r gist list")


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

    def test_a_repo_flag_does_not_get_round_a_refusal(self):
        for deny in self.denies:
            self.assertEqual([c for c in FLAGGED if not refused(deny, "Bash", c)], [])

    def test_the_other_nouns_are_refused(self):
        for deny in self.denies:
            self.assertEqual([c for c in NOUNS if not refused(deny, "Bash", c)], [])

    def test_the_reads_still_run(self):
        for deny in self.denies:
            self.assertEqual([c for c in READS if refused(deny, "Bash", c)], [])


if __name__ == "__main__":
    unittest.main()
