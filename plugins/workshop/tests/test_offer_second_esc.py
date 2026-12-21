import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.tools import Tools  # noqa: E402

OFFER = "Auto mode works better when it knows your environment. Takes about a minute.\n\n❯ 1. Yes\n  2. Not now\n  3. Don't show again"
IDLE = "❯\n  auto mode on"


class SecondEsc(unittest.TestCase):
    def test_an_offer_closed_by_the_second_esc_gets_the_note(self):
        calls, reads = [], iter([OFFER, OFFER, IDLE])

        def herdr(argv, **_):
            calls.append(argv[2])
            return SimpleNamespace(stdout=next(reads, IDLE))

        with mock.patch("workshop.tools.herdr_run", herdr), mock.patch("workshop.tools.run", lambda *argv, **_: calls.append(argv[2] + ":" + argv[-1])), mock.patch("workshop.tools.time.sleep"):
            Tools().prompt("agent", "note")
        self.assertEqual(calls[-1], "prompt:60000")


if __name__ == "__main__":
    unittest.main()
