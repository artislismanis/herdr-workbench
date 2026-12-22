import isolation  # noqa: F401
import time
import unittest

from test_pack import pack


class LongLine(unittest.TestCase):
    def test_a_long_line_is_read_fast(self):
        line = "const a: " + "=(x):" * 12_000
        start = time.monotonic()
        pack.defined(line)
        self.assertLess(time.monotonic() - start, 1)


if __name__ == "__main__":
    unittest.main()
