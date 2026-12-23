import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import scrubbed  # noqa: E402


class Part(unittest.TestCase):
    def test_the_denied_part_of_a_compound_command_is_cut(self):
        part = "curl -u admin:Zq8vLm3NpR7tWx2K https://internal.example/x"
        self.assertNotIn("Zq8vLm3NpR7tWx2K", scrubbed(f"Ask: May I run `{part}`?", {"a": f"cd /x && {part}"}))


if __name__ == "__main__":
    unittest.main()
