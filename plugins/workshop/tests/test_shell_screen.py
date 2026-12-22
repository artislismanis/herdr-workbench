import isolation  # noqa: F401
import unittest

from workshop.shell import AUTO_MODE, TRUST, on_screen  # noqa: E402

PANE = """
  You already have
  auto-mode
  entries — add to
  them, or start
  fresh?

  ❯ 1. Add to them
       (keeps
       your
       existing
       entries)
    2. Start fresh
       (replaces
       the
       environment
       section)
    3. Cancel

  enter to confirm
  · esc to cancel
"""


class OnScreen(unittest.TestCase):
    def test_the_auto_mode_dialog_in_a_narrow_pane_is_named(self):
        joined = " | ".join(line.strip() for line in PANE.splitlines() if line.strip())[-300:]
        self.assertEqual(on_screen(joined), AUTO_MODE)

    def test_the_other_kinds_are_as_they_were(self):
        self.assertEqual(on_screen("Yes, I trust this folder"), TRUST)
        self.assertEqual(on_screen("plan mode on"), "plan mode")
        self.assertEqual(on_screen("Allow edit?"), "a prompt")

    def test_only_the_words_of_the_real_trust_prompts_name_it(self):
        screens = {
            "❯ No, exit | Yes, I trust this | folder | enter to confirm · esc | to cancel": TRUST,
            "Do you trust this folder? | Allow edit?": "a prompt",
            "Yes, trust every | listed worktree": TRUST,
            "Yes, add it | No, start | without it": TRUST,
            "Read the untrusted input. | Allow edit?": "a prompt",
            "Edit test_trust_blocked_note.py | Allow edit?": "a prompt",
        }
        for screen, kind in screens.items():
            with self.subTest(screen=screen):
                self.assertEqual(on_screen(screen), kind)


if __name__ == "__main__":
    unittest.main()
