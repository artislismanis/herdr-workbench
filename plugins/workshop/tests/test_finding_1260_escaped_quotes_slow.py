"""A denied search with many escaped quotes is cleaned in under a second."""

import isolation  # noqa: F401
import time
import unittest
from unittest import mock

from workshop.engine_base import scrubbed

TEXT = "The quiet harbour is here."
SEARCH = "grep -E 'amber lamp|quiet harbour|stone bridge' notes.txt"


class Escaped(unittest.TestCase):
    def test_a_search_with_many_escaped_quotes_takes_under_a_second(self):
        for word in ('\\"' * 15_000, '\\"a' * 10_000, '{\\"k\\":\\"v\\"},' * 2_300):
            command = f"grep {word} x; {SEARCH}"
            self.assertLess(len(command), 60_000)
            took = []
            with mock.patch("shutil.which", return_value=None):
                for _ in range(3):  # the best of three, as a busy machine slows one
                    start = time.perf_counter()
                    self.assertEqual(scrubbed(TEXT, {"a": command}), TEXT)
                    took.append(time.perf_counter() - start)
                    if took[-1] < 1:
                        break
            self.assertLess(min(took), 1, word[:12])


if __name__ == "__main__":
    unittest.main()
