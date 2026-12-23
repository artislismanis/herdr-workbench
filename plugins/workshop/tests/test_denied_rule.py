import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import scrubbed  # noqa: E402


class Rule(unittest.TestCase):
    def test_a_command_quoted_after_denied_by_is_cut(self):
        value = "".join(["Zq8v", "Lm3N", "pR7t", "Wx2K"])  # in parts, so no scanner reads it as real
        command = f"curl -u admin:{value} https://internal.example/x"
        self.assertNotIn(value, scrubbed(f"The call was denied by `{command}`.", {"a": command}))


if __name__ == "__main__":
    unittest.main()
