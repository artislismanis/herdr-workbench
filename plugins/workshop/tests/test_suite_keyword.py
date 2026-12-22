import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import suite  # noqa: E402


class Keyword(unittest.TestCase):
    def test_a_pytest_keyword_is_not_read_as_a_command(self):
        for argv in (["pytest", "-n", "auto", "-k", "not git"], ["pytest", "-k", "kill"], ["pytest", "-k", "board or workshop"]):
            with self.subTest(argv=argv):
                self.assertEqual(suite.refused(argv), "")


if __name__ == "__main__":
    unittest.main()
