import isolation  # noqa: F401
import unittest

from workshop import followups


def draft(where: str) -> dict[str, str]:
    return {"title": "t", "problem": "p", "where": where, "fix": "f", "test": "t"}


class HomePath(unittest.TestCase):
    def test_a_relative_path_with_a_home_folder_is_not_private(self) -> None:
        self.assertEqual(followups.private(draft("src/home/page.py:3")), "")

    def test_a_path_under_the_home_folder_is_private(self) -> None:
        self.assertEqual(followups.private(draft("/home/data/x.py:1")), "a path under the home folder")


if __name__ == "__main__":
    unittest.main()
