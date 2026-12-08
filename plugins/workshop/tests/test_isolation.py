import isolation  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path

from isolation import ROOT

NAMES = ("WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS", "WORKSHOP_REPOS")


class Isolation(unittest.TestCase):
    def test_tests_never_read_your_own_pipelines_or_prompts(self):
        for name in NAMES:
            self.assertTrue(os.environ[name].startswith(ROOT))

    def test_temp_folders_land_under_the_root(self):
        self.assertTrue(tempfile.mkdtemp().startswith(ROOT))

    def test_every_test_module_imports_isolation_first(self):
        for module in sorted(Path(__file__).parent.glob("test_*.py")):
            first = next(line for line in module.read_text(encoding="utf-8").splitlines() if line.startswith(("import ", "from ")))
            self.assertEqual(first, "import isolation  # noqa: F401", module.name)
