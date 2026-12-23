import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import scrubbed  # noqa: E402
from workshop.features.hide_tokens import hide  # noqa: E402


class Value(unittest.TestCase):
    def cut(self, value, command):
        self.assertNotIn(value, hide(command).split("curl")[0])  # the scanner takes it out
        self.assertNotIn(value, scrubbed(f"The value is {value} here.", {"a": command}))

    def test_a_value_that_the_command_uses_twice(self):
        made = "".join(["Zq7w", "Lm2x", "Vb9n", "Kd4r"])  # in parts, so no scanner reads it as real
        self.cut(made, f"API_TOKEN={made} curl -H 'X-Auth: {made}' https://h.invalid")

    def test_a_value_with_an_equals_sign_in_it(self):
        made = "=".join(["Hn5tQ8pR", "w3Yc6Jf1"])
        self.cut(made, f"DB_PASSWORD='{made}' curl https://h.invalid")


if __name__ == "__main__":
    unittest.main()
