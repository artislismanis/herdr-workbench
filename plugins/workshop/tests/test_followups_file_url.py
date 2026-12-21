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

    def test_a_home_path_behind_a_prefix_is_private(self) -> None:
        for where in (
            "vscode-remote://wsl+Ubuntu/home/data/x",
            "file://wsl.localhost/Ubuntu/home/data/x",
            "file://localhost/home/bob/x",
            "-I/home/data/include",
            "/var/home/bob/x",
            "/c/Users/bob/x.py",
            "/cygdrive/c/Users/bob/x",
            "/mnt/wsl/Users/x",
            "C:\\Users\\bob\\x.py",
            "\\\\wsl.localhost\\Ubuntu\\home\\data\\x",
        ):
            with self.subTest(where=where):
                self.assertEqual(followups.private(draft(where)), "a path under the home folder")

    def test_a_deep_or_escaped_or_lower_case_path_is_private(self) -> None:
        for where in (
            "/a/b/c/d/home/bob/x",
            "/mnt/wsl/docker-desktop-bind-mounts/Ubuntu/home/bob/x",
            "C:\\\\Users\\\\bob\\\\x.py",
            "c:\\users\\bob\\x.py",
            "/mnt/c/Users/bob",
            "\\\\wsl$\\Ubuntu\\home\\bob\\x",
        ):
            with self.subTest(where=where):
                self.assertEqual(followups.private(draft(where)), "a path under the home folder")

    def test_a_relative_path_with_a_users_folder_is_private(self) -> None:
        for where in ("web/Users/list.ts", "src/home/page.py:3"):
            with self.subTest(where=where):
                self.assertEqual(followups.private(draft(where)), "a path under the home folder")


if __name__ == "__main__":
    unittest.main()
