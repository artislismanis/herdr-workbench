import isolation  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from isolation import ROOT
from workshop import launch, pipeline, schedule, throttle

NAMES = ("WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS", "WORKSHOP_REPOS")


class Isolation(unittest.TestCase):
    def test_tests_never_read_your_own_pipelines_or_prompts(self):
        for name in NAMES:
            self.assertTrue(os.environ[name].startswith(ROOT))

    def test_home_and_the_xdg_folders_are_under_the_root(self):
        for name in ("HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME"):
            self.assertTrue(os.environ[name].startswith(ROOT), name)
        for name in ("WORKSHOP_CONFIG", "CLAUDE_CONFIG_DIR"):
            self.assertNotIn(name, os.environ)

    def test_every_default_folder_workshop_reads_is_under_the_root(self):
        with mock.patch.dict(os.environ):
            for name in NAMES:
                del os.environ[name]
            found = [Path.home(), launch.config_path(), launch.state_root(), throttle.usage_path(), schedule.dropin()]
            found += [folder for kind in ("pipelines", "prompts") for source, folder in pipeline.folders(kind, repo="x") if source != "workshop"]
        for path in found:
            self.assertTrue(path.is_relative_to(ROOT), path)

    def test_temp_folders_land_under_the_root(self):
        self.assertTrue(tempfile.mkdtemp().startswith(ROOT))

    def test_every_test_module_imports_isolation_first(self):
        for module in sorted(Path(__file__).parent.glob("test_*.py")):
            first = next(line for line in module.read_text(encoding="utf-8").splitlines() if line.startswith(("import ", "from ")))
            self.assertEqual(first, "import isolation  # noqa: F401", module.name)
