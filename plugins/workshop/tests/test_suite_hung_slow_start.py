import isolation  # noqa: F401
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_suite_hung  # noqa: E402


class SlowStart(unittest.TestCase):
    def test_the_test_of_those_who_wait_passes_when_the_second_command_starts_late(self):
        spawn, calls = test_suite_hung.Hung.spawn, []

        def late(self, *args, **env):
            calls.append(args)
            if len(calls) == 2:
                time.sleep(3)
            return spawn(self, *args, **env)

        with mock.patch.object(test_suite_hung.Hung, "spawn", late):
            result = test_suite_hung.Hung("test_those_who_wait_see_the_program_and_not_its_arguments").run()
        self.assertEqual(len(calls), 2)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)


if __name__ == "__main__":
    unittest.main()
