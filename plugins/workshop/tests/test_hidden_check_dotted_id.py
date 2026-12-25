import isolation  # noqa: F401
import json
import tempfile
import unittest
from pathlib import Path

from workshop import hidden


class DottedId(unittest.TestCase):
    def test_the_name_at_the_end_of_a_dotted_id_is_held_back(self):
        with tempfile.TemporaryDirectory() as made:
            folder = Path(made)
            (folder / "tree" / "tests").mkdir(parents=True)
            (folder / "tree" / "tests" / "test_lock.py").write_text("class LockTest:\n    def test_locks(self):\n        pass\n", encoding="utf-8")
            entries = [{"line": 1, "files": ["tests/test_lock.py"], "test": "test_lock.LockTest.test_locks"}]
            (folder / "manifest.json").write_text(json.dumps({"lines": entries}), encoding="utf-8")
            self.assertFalse(hidden.quotes(folder, "the account stays open", entries, ""))
            self.assertTrue(hidden.quotes(folder, "test_locks wants a refusal", entries, ""))


if __name__ == "__main__":
    unittest.main()
