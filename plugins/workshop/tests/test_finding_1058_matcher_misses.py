"""The matcher of test calls loses no run to a `#` inside a word, or to a runner of the repo named `test`."""

import isolation  # noqa: F401
import unittest

from workshop.features import test_minutes


class Misses(unittest.TestCase):
    def test_a_hash_inside_a_word_starts_no_comment(self):
        runs = test_minutes.picker({})
        for command in ("echo $#; pytest", "echo ${#files[@]} && pytest", "git log --grep=#12; bats tests"):
            with self.subTest(command=command):
                self.assertTrue(runs(command))

    def test_a_runner_of_the_repo_named_test_still_counts(self):
        for commands, command in (({"touched": {"*": "bin/test {files}"}}, "bin/test a"), ({"test": 'script/test "$TEST"'}, "script/test a"), ({"qa": "./scripts/test"}, "./scripts/test")):
            with self.subTest(command=command):
                self.assertTrue(test_minutes.picker(commands)(command))


if __name__ == "__main__":
    unittest.main()
