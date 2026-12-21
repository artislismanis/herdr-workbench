import isolation  # noqa: F401
import tempfile
import tomllib
import unittest
from pathlib import Path

from workshop import livecheck


class ConfigIsValidToml(unittest.TestCase):
    def test_a_key_with_a_slash_or_a_dot_and_a_non_bmp_value_survive_the_write(self):
        table = {"path": "/x/\U0001F600", "environments": {"release/1.0": "preprod", "main": "prod"}}
        path = livecheck.write_config(Path(tempfile.mkdtemp()), "my.scratch", table, {})
        found = tomllib.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(found["repos"]["my.scratch"]["environments"], {"release/1.0": "preprod", "main": "prod"})
        self.assertEqual(found["repos"]["my.scratch"]["path"], "/x/\U0001F600")


if __name__ == "__main__":
    unittest.main()
