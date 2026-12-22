import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import listed, shared  # noqa: E402


class JoinedPaths(unittest.TestCase):
    def test_no_path_is_lost_where_commas_alone_part_them(self):
        for line in (
            "src/a.py#one,src/b.py,src/c.py",
            "`src/a.py#one`,`src/b.py`,`src/c.py`",
            "src/a.py#one,src/b.py#two,src/c.py",
            "docs/x.md#why,src/b.py,src/c.py",
        ):
            with self.subTest(line=line):
                self.assertTrue(shared(listed([line]), ["src/b.py"]))


if __name__ == "__main__":
    unittest.main()
