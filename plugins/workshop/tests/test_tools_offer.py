import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop import shell  # noqa: E402
from workshop.shell import AUTO_MODE, ToolError, on_screen  # noqa: E402
from workshop.tools import Tools  # noqa: E402

OFFER = "Teach auto mode about your\n  environment?\n  ❯ 1. Yes\n    2. Not now\n    3. Don't show again"
DIALOG = "You already have auto-mode entries\n  1. Add to them\n  2. Start fresh\n  3. Cancel"
SCROLLED = "Auto mode works better when it knows your environment. Takes about a minute.\n\n❯ 1. Yes\n  2. Not now\n  3. Don't show again\n\nEnter to select · Esc to cancel\n\n❯\n  auto mode on"
LIVE = "Auto mode works better when it knows your environment. Takes about a minute.\n\n❯ 1. Yes\n  2. Not now\n  3. Don't show again\n\nEnter to select · Esc to cancel\n" + "─" * 120 + "\n❯\n" + "─" * 120 + "\n  auto mode on (shift+tab to cycle)\n  ctx 12% · opus"
IDLE = "❯\n  auto mode on"


class ClearOffer(unittest.TestCase):
    def sent(self, *screens):
        """The calls herdr got for a prompt, with the screen read each time."""
        calls, reads = [], iter(screens)

        def herdr(argv, **_):
            calls.append(argv[2])
            return SimpleNamespace(stdout=next(reads, screens[-1]))

        with mock.patch("workshop.tools.herdr_run", herdr), mock.patch("workshop.tools.run", lambda *argv, **_: calls.append(argv[2] + ":" + argv[-1])), mock.patch("workshop.tools.time.sleep"):
            Tools().prompt("agent", "note")
        return calls

    def test_the_offer_is_named_by_its_wording(self):
        self.assertEqual(on_screen(" | ".join(OFFER.split("\n"))), shell.AUTO_MODE_OFFER)
        self.assertEqual(on_screen(DIALOG), AUTO_MODE)

    def test_the_offer_with_its_title_scrolled_off_is_still_named(self):
        self.assertEqual(on_screen(SCROLLED), shell.AUTO_MODE_OFFER)
        self.assertEqual(self.sent(SCROLLED, IDLE), ["read", "send-keys:esc", "read", "prompt:60000"])

    def test_the_live_offer_is_read_whole_before_any_cut(self):
        self.assertGreater(len(" | ".join(LIVE.split("\n"))), 300)
        self.assertEqual(self.sent(LIVE, IDLE), ["read", "send-keys:esc", "read", "prompt:60000"])

    def test_an_idle_agent_gets_no_key(self):
        self.assertEqual(self.sent(IDLE), ["read", "prompt:60000"])

    def test_esc_closes_the_offer_before_the_note(self):
        self.assertEqual(self.sent(OFFER, IDLE), ["read", "send-keys:esc", "read", "prompt:60000"])

    def test_esc_closes_the_dialog_before_the_note(self):
        self.assertEqual(self.sent(DIALOG, IDLE), ["read", "send-keys:esc", "read", "prompt:60000"])

    def test_a_dialog_esc_cannot_close_stops_the_note(self):
        with self.assertRaises(ToolError) as stop:
            self.sent(DIALOG)
        self.assertIn("after esc", str(stop.exception))


if __name__ == "__main__":
    unittest.main()
