import isolation  # noqa: F401
import unittest

from workshop import followups


def draft(where: str) -> dict[str, str]:
    return {"title": "t", "problem": "p", "where": where, "fix": "f", "test": "t"}


class BackslashDepth(unittest.TestCase):
    def test_a_home_path_with_four_backslashes_is_private(self) -> None:
        for where in ("C:\\\\\\\\Users\\\\\\\\bob\\\\\\\\x.py", "\\\\\\\\home\\\\\\\\bob\\\\\\\\x"):
            self.assertNotEqual(followups.private(draft(where)), "", where)


if __name__ == "__main__":
    unittest.main()
