import isolation  # noqa: F401
import time
import unittest

from workshop import followups


def draft(where: str) -> dict[str, str]:
    return {"title": "t", "problem": "p", "where": where, "fix": "f", "test": "t"}


class BackslashRun(unittest.TestCase):
    def test_a_long_run_of_backslashes_is_checked_in_linear_time(self) -> None:
        start = time.monotonic()
        for where in ("\\" * 40_000 + "home", "C:" + "\\" * 40_000 + "x", "/a+" * 13_000):
            self.assertEqual(followups.private(draft(where)), "")
        self.assertLess(time.monotonic() - start, 1.0)


if __name__ == "__main__":
    unittest.main()
