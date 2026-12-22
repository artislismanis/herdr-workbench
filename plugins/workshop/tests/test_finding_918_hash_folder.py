import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import shared  # noqa: E402
from workshop.features.plan_check import files  # noqa: E402


class HashFolder(unittest.TestCase):
    def test_a_bare_file_holds_its_parts_under_a_folder_with_a_hash(self):
        for ours, theirs in (("c#/a.py", "c#/a.py#one"), ("c#/a.py#one", "c#/a.py")):
            with self.subTest(ours=ours):
                self.assertEqual(shared([ours], [theirs]), "c#/a.py#one")

    def test_the_clash_count_keeps_the_whole_path(self):
        self.assertEqual(files(["c#/a.py#one", "c#/b.py"]), {"c#/a.py", "c#/b.py"})


if __name__ == "__main__":
    unittest.main()
