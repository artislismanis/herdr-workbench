"""A side that is read on disk is read at the base too, or the pair fails."""

import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_engine_dropping import git  # noqa: E402
from test_pairs import API, SIDES, Repo, table  # noqa: E402


class SameFileAtBase(Repo):
    def one_side_changes(self, file):
        self.write({".workshop/pairs.toml": table(sides=[{**SIDES[0], "file": file}, SIDES[1]])})
        self.commit()
        git(self.work, "push", "-q", "origin", "topic:main")
        self.write({"api.py": API.replace("users", "people")})
        self.fails("users route")

    def test_a_dot_in_the_middle_of_a_path(self):
        self.write({"src/api.py": API})
        os.symlink("../api.py", self.work / "src" / "link.py")
        self.one_side_changes("src/./link.py")

    def test_a_slash_after_the_file(self):
        self.one_side_changes("api.py/")

    def test_a_link_with_a_full_path_inside_the_repo(self):
        os.symlink(self.work / "api.py", self.work / "full.py")
        self.one_side_changes("full.py")

    def test_a_link_that_leaves_the_repo_and_comes_back(self):
        os.symlink("../work/api.py", self.work / "round.py")
        self.one_side_changes("round.py")


if __name__ == "__main__":
    unittest.main()
