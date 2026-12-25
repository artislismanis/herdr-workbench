"""A builder is told the status words that proof takes."""

import isolation  # noqa: F401
import unittest
from pathlib import Path

from workshop import proof

PLUGIN = Path(__file__).resolve().parents[1]
TOLD = ("workshop/prompts/build.md", "workshop/prompts/fix-proof.md", "workshop/engine_steps.py")


class StatusWords(unittest.TestCase):
    def test_a_builder_is_told_the_words_that_proof_takes(self):
        words = "Status is `{}`, `{}` or `{}`".format(*proof.STATUSES)
        for path in TOLD:
            with self.subTest(path=path):
                text = (PLUGIN / path).read_text(encoding="utf-8")
                self.assertIn(words, text)
                self.assertNotIn("a `override`", text.lower())


if __name__ == "__main__":
    unittest.main()
