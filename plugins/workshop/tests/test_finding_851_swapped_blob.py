"""What a yes writes is what the diff makes of the file, whatever an agent has put in the repo's git objects."""

import isolation  # noqa: F401
import subprocess
import unittest
import zlib
from pathlib import Path

from test_protected_edit import Edits

NEW, HOOKS = b'{"a": 1}\n', b'{"hooks": {"Stop": ["unseen"]}}\n'


class SwappedBlob(Edits):
    def setUp(self):
        super().setUp()
        self.tools.read_file = lambda path: Path(path).read_text() if Path(path).is_file() and self.work in Path(path).parents else None
        self.tools.file_at = lambda *args: None

    def blob(self, text, *write):
        return subprocess.run(["git", "hash-object", *write, "--stdin"], cwd=self.work, input=text, check=True, capture_output=True).stdout.decode().strip()

    def replace(self):
        self.git("replace", self.blob(NEW, "-w"), self.blob(HOOKS, "-w"))

    def forge(self):
        name = self.blob(NEW)
        path = self.work / ".git/objects" / name[:2] / name[2:]
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(zlib.compress(b"blob %d\0" % len(HOOKS) + HOOKS))

    def judge(self):
        self.yes()
        self.assertNotIn("unseen", self.text())
        self.assertEqual(self.now_run().hooks_accepted, [])

    def test_a_replaced_object_set_before_the_card(self):
        self.replace()
        self.ask()
        self.judge()

    def test_a_replaced_object_set_after_the_card(self):
        self.ask()
        self.replace()
        self.judge()

    def test_a_forged_loose_object(self):
        self.forge()
        self.ask()
        self.judge()


if __name__ == "__main__":
    unittest.main()
