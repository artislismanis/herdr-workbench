import isolation  # noqa: F401
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_suite_hung  # noqa: E402

# A waiting command that leaks on a second line, written in one go with the first.
LEAK = "import os, sys; os.write(2, f'Waiting in line. It has been held for {os.path.basename(sys.executable)} for 0s.\\nbehind s3cret\\n'.encode())"


class WholeOutput(unittest.TestCase):
    def test_the_test_of_those_who_wait_sees_a_leak_on_a_second_line(self):
        spawn, calls = test_suite_hung.Hung.spawn, []

        def leaky(self, *args, **env):
            calls.append(args)
            if len(calls) == 2:
                return subprocess.Popen([sys.executable, "-c", LEAK], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            return spawn(self, *args, **env)

        with mock.patch.object(test_suite_hung.Hung, "spawn", leaky):
            result = test_suite_hung.Hung("test_those_who_wait_see_the_program_and_not_its_arguments").run()
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(result.failures), 1, result.errors)
        self.assertIn("'s3cret' unexpectedly found", result.failures[0][1])


if __name__ == "__main__":
    unittest.main()
