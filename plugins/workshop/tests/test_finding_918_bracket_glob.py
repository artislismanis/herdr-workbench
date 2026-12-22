import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import Park, owned_files  # noqa: E402


class BracketGlob(unittest.TestCase):
    def test_a_bracket_glob_with_no_folder_is_refused(self):
        with self.assertRaisesRegex(Park, "has a glob"):
            owned_files([" 1 src/a.py test_[ab].py"], 1)


if __name__ == "__main__":
    unittest.main()
