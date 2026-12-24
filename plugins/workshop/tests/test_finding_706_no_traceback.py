"""A map or pattern that Python rejects with a plain ValueError is named, with no traceback."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_pairs import SIDES, Repo, table  # noqa: E402


class NoTraceback(Repo):
    def test_flags_that_clash_name_the_pair_and_the_next_pair_is_checked(self):
        bad = table("one", [SIDES[0], {"file": "client.ts", "pattern": "(?a)(?u)x"}])
        self.write({".workshop/pairs.toml": bad + table("two")})
        self.assertNotIn("Traceback", self.fails("Pair 1 'one'", "isn't a valid", "2 checked"))

    def test_a_number_too_long_to_read_names_the_map(self):
        self.write({".workshop/pairs.toml": "x = " + "1" * 5000 + "\n"})
        self.assertNotIn("Traceback", self.fails("isn't valid TOML"))


if __name__ == "__main__":
    unittest.main()
