import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.board import message_rows  # noqa: E402


class MergeAfterKey(unittest.TestCase):
    """A key from a repo with several sources has a colon, and a file's name can have a dot: docs/reference/work-items.md, "Several sources"."""

    def test_the_merge_after_command_keeps_the_whole_key(self):
        for ref in ("web/gh:301", "web/md:dark-mode", "web/md:v1.2-fix"):
            with self.subTest(ref):
                said = f"It merges only after: the release. Clear it with workshop merge-after {ref}."
                self.assertIn(f"workshop merge-after {ref}", [line.text for line in message_rows(said, 56)])


if __name__ == "__main__":
    unittest.main()
