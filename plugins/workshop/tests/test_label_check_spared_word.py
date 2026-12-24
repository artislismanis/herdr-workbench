# Run: python3 -m unittest discover -s plugins/workshop/tests
import isolation  # noqa: F401
import unittest

from workshop.label_check import refused  # noqa: E402


class Spared(unittest.TestCase):
    def test_a_label_flag_that_takes_the_removal_word_as_its_value_is_refused(self):
        for words in ("issue edit 5 --add-label --remove-label=x,ai", "issue create --label --remove-label=x,ai", "pr create -l --remove-label=x,ai", "issue create -wl --remove-label=x,ai"):
            with self.subTest(words=words):
                self.assertTrue(refused(words.split(), {"ai"}))
        self.assertFalse(refused("issue edit 5 --remove-label=ai --add-label bug".split(), {"ai"}))


if __name__ == "__main__":
    unittest.main()
