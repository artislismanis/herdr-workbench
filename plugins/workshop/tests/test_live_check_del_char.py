import isolation  # noqa: F401
import tempfile
import tomllib
import unittest
from pathlib import Path

from workshop import livecheck


class DeleteCharacter(unittest.TestCase):
    def test_a_value_with_the_delete_character_is_valid_toml(self):
        table = {"path": "/x/a\x7fb", "environments": {"main": "prod"}}
        path = livecheck.write_config(Path(tempfile.mkdtemp()), "scratch", table, {})
        found = tomllib.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(found["repos"]["scratch"]["path"], "/x/a\x7fb")


if __name__ == "__main__":
    unittest.main()
