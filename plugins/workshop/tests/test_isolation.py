import isolation  # noqa: F401
import contextlib
import io
import os
import shutil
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

    def old_root(self, folder, name="workshop-tests-old"):
        """An old root with a file in a nested folder."""
        root = Path(folder) / name
        (root / "a" / "b").mkdir(parents=True)
        (root / "a" / "b" / "file").write_text("x")
        os.utime(root, (time.time() - DAY - 60,) * 2)
        return root

    def seal(self, path, mode):
        """Sets a mode, and puts it back in a cleanup so a failed test leaves no root for the next sweep to hit."""
        os.chmod(path, mode)
        self.addCleanup(lambda: os.path.lexists(path) and os.chmod(path, 0o700))

    @unittest.skipIf(os.getuid() == 0, "modes don't bind root")
    def test_the_sweep_removes_a_root_holding_a_sealed_folder(self):
        for mode in (0o000, 0o300, 0o400, 0o500, 0o600):
            with self.subTest(mode=oct(mode)):
                folder = Path(tempfile.mkdtemp())
                root = self.old_root(folder)
                self.seal(root / "a", mode)
                sweep(folder)
                self.assertFalse(root.exists())

    @unittest.skipIf(os.getuid() == 0, "modes don't bind root")
    def test_the_sweep_removes_a_sealed_root(self):
        folder = Path(tempfile.mkdtemp())
        root = self.old_root(folder)
        self.seal(root, 0o000)
        sweep(folder)
        self.assertFalse(root.exists())

    @unittest.skipIf(os.getuid() == 0, "modes don't bind root")
    def test_the_sweep_unlinks_a_link_without_following_it(self):
        folder = Path(tempfile.mkdtemp())
        outside = Path(tempfile.mkdtemp()) / "outside"
        outside.mkdir()
        (outside / "keep").write_text("x")
        self.seal(outside, 0o500)
        root = self.old_root(folder)
        (root / "a" / "link").symlink_to(outside)
        self.seal(root / "a", 0o500)
        sweep(folder)
        self.assertFalse(root.exists())
        self.assertEqual((oct(outside.stat().st_mode & 0o777), (outside / "keep").exists()), ("0o500", True))

    @unittest.skipIf(os.getuid() == 0, "modes don't bind root")
    def test_a_root_that_cannot_be_removed_is_named_and_the_others_still_go(self):
        folder = Path(tempfile.mkdtemp())
        stuck, other = self.old_root(folder, "workshop-tests-a"), self.old_root(folder, "workshop-tests-b")
        self.seal(folder, 0o500)  # Its children can't be removed, though the sweep may still open them.
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            sweep(folder)
        self.assertIn(str(stuck), err.getvalue())
        self.assertIn(str(other), err.getvalue())
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o500)

    def test_a_root_that_is_already_gone_is_not_reported(self):
        folder = Path(tempfile.mkdtemp())
        root = self.old_root(folder)
        err = io.StringIO()
        with mock.patch.object(Path, "glob", return_value=[root]), contextlib.redirect_stderr(err):
            shutil.rmtree(root)
            sweep(folder)
        self.assertEqual(err.getvalue(), "")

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
