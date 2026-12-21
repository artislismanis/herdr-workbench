import isolation  # noqa: F401
import unittest

from workshop import followups


def draft(where: str) -> dict[str, str]:
    return {"title": "t", "problem": "p", "where": where, "fix": "f", "test": "t"}


class HomePath(unittest.TestCase):
    def test_a_relative_path_with_a_home_folder_is_private(self) -> None:
        self.assertEqual(followups.private(draft("src/home/page.py:3")), "a path under the home folder")

    def test_a_path_that_names_a_home_folder_in_any_form_is_private(self) -> None:
        for where in ("c:/users/bob/x.py", "/mnt/c/users/bob/x", "../../home/bob/.ssh", "\\Users\\bob\\x", "\\/home\\/bob\\/x", "~bob/x"):
            with self.subTest(where=where):
                self.assertEqual(followups.private(draft(where)), "a path under the home folder")

    def test_text_without_a_home_folder_is_public(self) -> None:
        for where in ("~/x", "about ~5 min", "docs/how-to/home.md", "the home page loads", "users can log in"):
            with self.subTest(where=where):
                self.assertEqual(followups.private(draft(where)), "")

    def test_a_path_under_the_home_folder_is_private(self) -> None:
        self.assertEqual(followups.private(draft("/home/data/x.py:1")), "a path under the home folder")


if __name__ == "__main__":
    unittest.main()
