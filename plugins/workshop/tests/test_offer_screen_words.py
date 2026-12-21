import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.tools import Tools  # noqa: E402


class OrdinaryWords(unittest.TestCase):
    def sent(self, screen):
        calls = []

        def herdr(argv, **_):
            calls.append(argv[2])
            return SimpleNamespace(stdout=screen)

        with mock.patch("workshop.tools.herdr_run", herdr), mock.patch("workshop.tools.run", lambda *argv, **_: calls.append(argv[2] + ":" + argv[-1])), mock.patch("workshop.tools.time.sleep"):
            Tools().prompt("agent", "note")
        return calls

    def test_a_reply_that_says_start_fresh_gets_no_key(self):
        self.assertEqual(self.sent("The retry will start fresh from the branch.\n❯\n  auto mode on"), ["read", "prompt:60000"])

    def test_a_reply_that_says_environment_section_gets_no_key(self):
        self.assertEqual(self.sent("I updated the environment section of the README.\n❯\n  auto mode on"), ["read", "prompt:60000"])


if __name__ == "__main__":
    unittest.main()
