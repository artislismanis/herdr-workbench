import isolation  # noqa: F401
import unittest

from workshop import followups


def draft(where: str) -> dict[str, str]:
    return {"title": "t", "problem": "p", "where": where, "fix": "f", "test": "t"}


class FileUrl(unittest.TestCase):
    def test_a_file_url_under_the_home_folder_is_private(self) -> None:
        self.assertEqual(followups.private(draft("file:///home/data/x.py:1")), "a path under the home folder")

    def test_a_windows_home_path_seen_from_wsl_is_private(self) -> None:
        self.assertEqual(followups.private(draft("/mnt/c/Users/bob/x.py:3")), "a path under the home folder")


if __name__ == "__main__":
    unittest.main()
