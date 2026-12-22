import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import suite  # noqa: E402


class Forms(unittest.TestCase):
    def test_a_filter_in_a_short_form_is_not_read_as_a_command(self):
        for argv in (["pytest", "-vk", "not git"], ["pytest", "-qk", "kill"], ["pytest", "-xvk", "board or workshop"], ["pytest", "-vm", "not rm"], ["npx", "jest", "-t", "kill"], ["npx", "playwright", "test", "-g", "rm"], ["npx", "jest", "--testNamePattern", "kill"], ["npx", "jest", "--testNamePattern=kill"], ["npx", "vitest", "-t", "kill"], ["npx", "mocha", "-g", "kill"], ["npx", "mocha", "-f", "kill"], ["npx", "playwright", "test", "--grep-invert", "rm"]):
            with self.subTest(argv=argv):
                self.assertEqual(suite.refused(argv), "")

    def test_a_module_after_bundled_flags_is_still_refused(self):
        argv = ["uvx", "--with", "pytest-xdist==3.9.0", "python", "-Im", "pkill"]
        self.assertNotEqual(suite.refused(argv), "")


if __name__ == "__main__":
    unittest.main()
