import isolation  # noqa: F401
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from isolation import DAY, ROOT, sweep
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

    def test_the_sweep_removes_roots_a_day_old_and_leaves_fresher_ones(self):
        folder = Path(tempfile.mkdtemp())
        old, fresh, other = (folder / name for name in ("workshop-tests-old", "workshop-tests-fresh", "bats-run-old"))
        for path in (old, fresh, other):
            (path / "deep").mkdir(parents=True)
            (path / "deep" / "file").write_text("x")
        os.utime(old, (time.time() - DAY - 60,) * 2)
        os.utime(other, (time.time() - DAY - 60,) * 2)
        sweep(folder)
        self.assertEqual((old.exists(), fresh.exists(), other.exists()), (False, True, True))

    def test_importing_isolation_sweeps_the_old_roots_in_the_temp_folder(self):
        folder = Path(tempfile.mkdtemp())
        old, fresh = folder / "workshop-tests-old", folder / "workshop-tests-fresh"
        for path in (old, fresh):
            path.mkdir()
        os.utime(old, (time.time() - DAY - 60,) * 2)
        code = f"import sys; sys.path.insert(0, {str(Path(__file__).parent)!r}); import isolation"
        subprocess.run([sys.executable, "-c", code], env={**os.environ, "TMPDIR": str(folder)}, check=True)
        self.assertEqual((old.exists(), fresh.exists()), (False, True))

    def test_every_test_module_imports_isolation_first(self):
        for module in sorted(Path(__file__).parent.glob("test_*.py")):
            first = next(line for line in module.read_text(encoding="utf-8").splitlines() if line.startswith(("import ", "from ")))
            self.assertEqual(first, "import isolation  # noqa: F401", module.name)
