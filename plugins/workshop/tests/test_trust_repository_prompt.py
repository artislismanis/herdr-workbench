import isolation  # noqa: F401
import unittest

from workshop.shell import TRUST, on_screen


class RepositoryTrust(unittest.TestCase):
    def test_the_trust_prompts_of_a_repository_are_named(self):
        for choice in ("Yes, I trust this repository", "Yes, I trust this repository and my home folder"):
            with self.subTest(choice=choice):
                self.assertEqual(on_screen(f"❯ No, exit | {choice} | Enter to confirm · Esc to cancel"), TRUST)

    def test_the_trust_prompt_of_a_linked_worktree_is_named(self):
        screen = (
            "Trust this repository? | | │ /home/me/repo | │ Opened from /home/me/linked | | Files here can run code without asking. | "
            "Learn more: https://code.claude.com/docs/en/permissions | | ❯ No, exit | Yes, I trust this repository | | enter to confirm · esc to cancel"
        )
        self.assertEqual(on_screen(screen), TRUST)


if __name__ == "__main__":
    unittest.main()
