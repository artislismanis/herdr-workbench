import unittest

from workshop.shell import TRUST, on_screen


class RepositoryTrust(unittest.TestCase):
    def test_the_trust_prompts_of_a_repository_are_named(self):
        for choice in ("Yes, I trust this repository", "Yes, I trust this repository and my home folder"):
            with self.subTest(choice=choice):
                self.assertEqual(on_screen(f"❯ No, exit | {choice} | Enter to confirm · Esc to cancel"), TRUST)


if __name__ == "__main__":
    unittest.main()
