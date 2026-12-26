"""A denied search of 60 KB inside many brackets is cleaned in under a second."""

import isolation  # noqa: F401
import itertools
import time
import unittest
from unittest import mock

from workshop.engine_base import DENIED_TEXT, scrubbed

DEPTH = 49


class Nested(unittest.TestCase):
    def test_a_long_search_inside_many_brackets_takes_under_a_second(self):
        words = [f"{''.join(three)} harbour" for three in itertools.islice(itertools.product("abcdefghij", repeat=3), 499)]
        text = "|".join(itertools.islice(itertools.cycle(words), 4900))
        command = f"{'$(' * DEPTH}grep -E 'x|{text}|y' x{')' * DEPTH}"
        self.assertLess(len(command), 60_000)
        took = []
        with mock.patch("shutil.which", return_value=None):
            for _ in range(3):  # the best of three, as a busy machine slows one
                start = time.perf_counter()
                self.assertEqual(scrubbed("The aaa harbour is here.", {"a": command}), f"The {DENIED_TEXT} is here.")
                took.append(time.perf_counter() - start)
        self.assertLess(min(took), 1)


if __name__ == "__main__":
    unittest.main()
