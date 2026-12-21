import isolation  # noqa: F401

import os
import unittest
from unittest import mock

import test_guard_allow
import test_guard_fails_closed
import test_guard_odd_config


class RunAgent(unittest.TestCase):
    def test_the_guard_tests_pass_when_a_run_agent_runs_them(self):
        suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromModule(m) for m in (test_guard_allow, test_guard_fails_closed, test_guard_odd_config))
        result = unittest.TestResult()
        with mock.patch.dict(os.environ, {"WORKSHOP_AGENT_ROLE": "run", "WORKSHOP_AGENT_GRANT": ""}):
            suite.run(result)
        self.assertEqual([str(test) for test, _ in result.failures + result.errors], [])
