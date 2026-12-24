import isolation  # noqa: F401
import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "rename_words.py"
spec = importlib.util.spec_from_file_location("rename_words", SCRIPT)
rename_words = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rename_words)


class Forms(unittest.TestCase):
    def test_a_swap_keeps_the_article_right(self):
        tables = rename_words.load(sorted(rename_words.TABLES.glob("*.toml")))[0]
        # The old words are split, so a run of the script over this file leaves them.
        before = "An " + "independent" + " review ended. It read what an " + "imple" + "ment run left."
        self.assertEqual(rename_words.swap(before, False, tables), "A second AI review ended. It read what a build run left.")
