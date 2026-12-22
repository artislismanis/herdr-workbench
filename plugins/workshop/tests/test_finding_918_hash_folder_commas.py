import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import listed  # noqa: E402


class HashFolderCommas(unittest.TestCase):
    def test_a_hash_folder_keeps_its_path_where_commas_alone_part_paths(self):
        for first in ("c#/a.py", "src/c#/a.py", "c#/", "`c#/a.py`"):
            with self.subTest(first=first):
                self.assertEqual(listed([f"{first},src/b.py"]), [first.strip("`"), "src/b.py"])


if __name__ == "__main__":
    unittest.main()
