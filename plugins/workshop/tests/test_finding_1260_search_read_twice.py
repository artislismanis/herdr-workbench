"""A phrase that also stands outside the searches of a denied command is cut, where `spacing` reads one search twice."""

import isolation  # noqa: F401
import unittest
from unittest import mock

from workshop.engine_base import DENIED_TEXT, scrubbed

PHRASE = "quiet harbour"
TEXT = f"'amber lamp|{PHRASE}|stone bridge'"


class ReadTwice(unittest.TestCase):
    def test_a_phrase_outside_the_search_is_cut(self):
        with mock.patch("shutil.which", return_value=None):
            for search in (f"grep x ]] grep {TEXT}", f"rg x ]] sudo rg {TEXT}"):
                for rest in (f" # y; {PHRASE}; z", f"; bash <<'E-F'\n{PHRASE}\nE-F"):
                    command = search + rest
                    with self.subTest(command):
                        self.assertEqual(scrubbed(f"The {PHRASE} is here.", {"a": command}), f"The {DENIED_TEXT} is here.")


if __name__ == "__main__":
    unittest.main()
