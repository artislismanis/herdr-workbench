import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import scrubbed  # noqa: E402
from workshop.features.hide_tokens import hide  # noqa: E402


class Value(unittest.TestCase):
    def cut(self, secret, command):
        self.assertNotIn(secret, hide(command).split("curl")[0])  # the scanner knows it as a secret
        self.assertNotIn(secret, scrubbed(f"The value is {secret} here.", {"a": command}))

    def test_a_secret_that_the_command_uses_twice(self):
        secret = "q7Rm2xK9vT4wZ8pL3nB6"
        self.cut(secret, f"API_TOKEN={secret} curl -H 'X-Auth: {secret}' https://h.invalid")

    def test_a_secret_with_an_equals_sign_in_it(self):
        secret = "Zx9=Kp4=Lm2=Qq7Wx"
        self.cut(secret, f"DB_PASSWORD='{secret}' curl https://h.invalid")


if __name__ == "__main__":
    unittest.main()
