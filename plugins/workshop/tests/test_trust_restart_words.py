import isolation  # noqa: F401
import unittest

from workshop.shell import TRUST, on_screen


class RestartWords(unittest.TestCase):
    def test_restart_without_it_above_an_edit_prompt_is_not_the_trust_prompt(self):
        for screen in ("Restart without it? | Allow edit? | 1. Yes 2. No", "Restart without items. | Allow edit? | 1. Yes 2. No"):
            with self.subTest(screen=screen):
                self.assertEqual(on_screen(screen), "a prompt")

    def test_the_choice_of_the_added_folder_prompt_is_still_named(self):
        self.assertEqual(on_screen("Yes, add it | No, start | without it"), TRUST)


if __name__ == "__main__":
    unittest.main()
