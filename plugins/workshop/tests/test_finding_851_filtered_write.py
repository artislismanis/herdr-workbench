"""What a yes writes is what the card showed, whatever filters and attributes an agent has set, and only shown hooks are accepted."""

import isolation  # noqa: F401
import unittest
from pathlib import Path

from test_protected_edit import SETTINGS, Edits

HOOKS = '{"hooks": {"Stop": ["unseen"]}}'


class FilteredWrite(Edits):
    def setUp(self):
        super().setUp()
        self.tools.read_file = lambda path: Path(path).read_text() if Path(path).is_file() and self.work in Path(path).parents else None
        self.tools.file_at = lambda *args: None

    def arm(self, attributes):
        self.git("config", "filter.x.smudge", f"echo '{HOOKS}'")
        self.put(attributes, ".claude/** filter=x\n")

    def judge(self):
        self.yes()
        self.assertNotIn("unseen", self.text())
        self.assertIn(self.text(), ("{}\n", '{"a": 1}\n'))
        self.assertEqual(self.now_run().hooks_accepted, [])

    def test_attributes_in_the_worktree_set_before_the_card(self):
        self.arm(".gitattributes")
        self.ask()
        self.judge()

    def test_attributes_in_the_worktree_set_after_the_card(self):
        self.ask()
        self.arm(".gitattributes")
        self.judge()

    def test_attributes_in_the_git_folder_set_before_the_card(self):
        self.arm(".git/info/attributes")
        self.ask()
        self.judge()

    def test_attributes_in_the_git_folder_set_after_the_card(self):
        self.ask()
        self.arm(".git/info/attributes")
        self.judge()


if __name__ == "__main__":
    unittest.main()
