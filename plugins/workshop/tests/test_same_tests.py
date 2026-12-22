import isolation  # noqa: F401
import importlib.util
import os
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path

TESTS = Path(__file__).resolve().parent
LISTED = """
import contextlib, io, unittest
def ids(suite):
    return [i for test in suite for i in (ids(test) if isinstance(test, unittest.TestSuite) else [test.id()])]
with contextlib.redirect_stdout(io.StringIO()):
    found = unittest.defaultTestLoader.discover("tests")
print(*ids(found), sep="\\n")
"""


@unittest.skipUnless(importlib.util.find_spec("pytest"), "needs pytest, which CI has")
class SameTests(unittest.TestCase):
    """A test that one runner repeats or misses gives a wrong count."""

    def names(self, *argv):
        env = {name: value for name, value in os.environ.items() if not name.startswith("PYTEST_")} | {"PYTHONPATH": f".{os.pathsep}tests"}
        done = subprocess.run([sys.executable, *argv], cwd=TESTS.parent, env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
        return Counter(".".join(line.replace("::", ".").split(".")[-2:]) for line in done.stdout.splitlines() if "test_" in line and " " not in line and ("::" in line or "pytest" not in argv))

    def test_pytest_and_unittest_pick_the_same_tests(self):
        by_pytest = self.names("-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "tests")
        by_unittest = self.names("-c", LISTED)
        self.assertGreater(len(by_unittest), 0)
        self.assertEqual((by_pytest - by_unittest, by_unittest - by_pytest), (Counter(), Counter()))


if __name__ == "__main__":
    unittest.main()
