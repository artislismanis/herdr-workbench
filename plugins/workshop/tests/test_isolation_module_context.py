import isolation  # noqa: F401
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_isolation


class ModuleContext(unittest.TestCase):
    def test_the_guard_refuses_a_module_context_as_pytest_never_leaves_it(self):
        module = Path(tempfile.mkdtemp()) / "test_entered.py"
        module.write_text("import unittest\n\n\ndef setUpModule():\n    unittest.enterModuleContext(patch)\n")
        guard = test_isolation.Isolation("test_no_test_module_leaves_its_undoing_to_a_module_cleanup")
        with mock.patch.object(Path, "glob", lambda folder, pattern: [module]):
            result = unittest.TextTestRunner(stream=io.StringIO()).run(guard)
        self.assertEqual((result.testsRun, len(result.failures), result.errors), (1, 1, []))
