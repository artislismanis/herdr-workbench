import isolation  # noqa: F401
import ast
import contextlib
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from isolation import DAY, ROOT, sweep

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import launch, pipeline, schedule, shell, throttle  # noqa: E402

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

    def fake_gh(self, says):
        """A folder with a `gh` in it that prints this."""
        folder = Path(tempfile.mkdtemp())
        (folder / "gh").write_text(f"#!/bin/sh\necho {says}\n")
        (folder / "gh").chmod(0o755)
        return folder

    def test_a_gh_call_with_no_fake_is_refused_and_says_why(self):
        done = subprocess.run(["gh", "pr", "list"], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("gh pr list: refused, as workshop's tests never call the real gh", done.stderr)
        self.assertIsNone(shell.OFFLINE.search(done.stderr), "workshop would wait and try again")

    def test_a_process_a_test_starts_never_reaches_the_gh_on_your_path(self):
        code = f"import sys; sys.path.insert(0, {str(Path(__file__).parent)!r}); import isolation, subprocess; print(isolation.REAL_ENV['PATH']); sys.exit(subprocess.run(['sh', '-c', 'gh api user'], stdout=sys.stderr).returncode)"
        path = f"{self.fake_gh('the real one')}{os.pathsep}{os.environ['PATH']}"
        done = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PATH": path}, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout.strip()), (1, path), done.stderr)
        self.assertIn("gh api user: refused", done.stderr)
        self.assertNotIn("the real one", done.stderr)

    def test_a_fake_gh_a_test_puts_first_on_path_answers(self):
        with mock.patch.dict(os.environ, {"PATH": f"{self.fake_gh('my own fake')}{os.pathsep}{os.environ['PATH']}"}):
            self.assertEqual(shell.run("gh", "pr", "list"), "my own fake\n")

    def test_two_workers_at_once_never_share_a_root_or_a_home(self):
        code = f"import sys; sys.path.insert(0, {str(Path(__file__).parent)!r}); import isolation; print(isolation.ROOT); print(isolation.HOME, flush=True); sys.stdin.read()"
        workers = [subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for _ in range(2)]
        for worker in workers:
            self.addCleanup(worker.communicate)
        found = [(worker.stdout.readline().strip(), worker.stdout.readline().strip()) for worker in workers]
        (root, home), (other_root, other_home) = found
        self.assertEqual(len({ROOT, root, other_root}), 3, found)
        self.assertNotEqual(home, other_home)
        for root, home in found:
            self.assertTrue(Path(home).is_relative_to(root), found)

    def test_a_root_with_a_home_in_it_still_imports(self):
        root = tempfile.mkdtemp()
        os.mkdir(os.path.join(root, "home"))
        code = f"import sys, tempfile; sys.path.insert(0, {str(Path(__file__).parent)!r}); real = tempfile.mkdtemp; tempfile.mkdtemp = lambda *a, **k: {root!r} if k.get('prefix') == 'workshop-tests-' else real(*a, **k); import isolation"
        subprocess.run([sys.executable, "-c", code], check=True)

    def test_each_module_of_the_board_imports_first(self):
        for name in ("backlog", "board", "boardview", "engine_reviews", "remind", "share", "stats", "updates"):
            with self.subTest(name):
                done = subprocess.run([sys.executable, "-c", f"import workshop.{name}"], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)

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

    def enforce_modes(self):
        """Makes the folder modes bind even for root, which they never do on their own: a folder needs r and x to be opened, and its parent w and x to lose a child. Without this a sealed folder seals nothing as root, and the tests below would prove nothing there."""
        if os.getuid() != 0 and not os.environ.get("WORKSHOP_TEST_FORCE_MODES"):
            return
        real_open, real_unlink, real_rmdir = os.open, os.unlink, os.rmdir

        def lacks(mode, bits):
            return mode & bits != bits

        def open_(path, flags, *args, dir_fd=None, **kw):
            info = os.stat(path, dir_fd=dir_fd, follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode) and lacks(info.st_mode, 0o500):
                raise PermissionError(13, "Permission denied", path)
            return real_open(path, flags, *args, dir_fd=dir_fd, **kw)

        def parent_mode(path, dir_fd):
            return os.fstat(dir_fd).st_mode if dir_fd is not None else os.stat(os.path.dirname(os.path.abspath(path))).st_mode

        def unlink(path, *, dir_fd=None):
            if lacks(parent_mode(path, dir_fd), 0o300):
                raise PermissionError(13, "Permission denied", path)
            return real_unlink(path, dir_fd=dir_fd)

        def rmdir(path, *, dir_fd=None):
            if lacks(parent_mode(path, dir_fd), 0o300):
                raise PermissionError(13, "Permission denied", path)
            return real_rmdir(path, dir_fd=dir_fd)

        for name, fake in (("open", open_), ("unlink", unlink), ("rmdir", rmdir)):
            patcher = mock.patch.object(os, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def seal(self, path, mode):
        """Sets a mode, and puts it back in a cleanup so a failed test leaves no root for the next sweep to hit."""
        os.chmod(path, mode)
        self.addCleanup(lambda: os.path.lexists(path) and os.chmod(path, 0o700))

    def test_the_sweep_removes_a_root_holding_a_sealed_folder(self):
        self.enforce_modes()
        for mode in (0o000, 0o300, 0o400, 0o500, 0o600):
            with self.subTest(mode=oct(mode)):
                folder = Path(tempfile.mkdtemp())
                root = self.old_root(folder)
                self.seal(root / "a", mode)
                sweep(folder)
                self.assertFalse(root.exists())

    def test_the_sweep_removes_a_sealed_root(self):
        self.enforce_modes()
        folder = Path(tempfile.mkdtemp())
        root = self.old_root(folder)
        self.seal(root, 0o000)
        sweep(folder)
        self.assertFalse(root.exists())

    def test_the_sweep_unlinks_a_link_without_following_it(self):
        self.enforce_modes()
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

    def test_a_root_that_cannot_be_removed_is_named_and_the_others_still_go(self):
        folder = Path(tempfile.mkdtemp())
        stuck, other = self.old_root(folder, "workshop-tests-a"), self.old_root(folder, "workshop-tests-b")
        (stuck / "a" / "stuck").write_text("x")
        real_unlink = os.unlink

        def unlink(path, *args, **kw):
            if os.path.basename(path) == "stuck":  # Fails the retry by full path too.
                raise PermissionError(13, "Permission denied", path)
            return real_unlink(path, *args, **kw)

        err = io.StringIO()
        # The folder's listing order is not fixed, so pin the stuck root first.
        with mock.patch.object(os, "unlink", unlink), mock.patch.object(Path, "glob", return_value=[stuck, other]), contextlib.redirect_stderr(err):
            sweep(folder)
        self.assertIn(str(stuck), err.getvalue())
        self.assertNotIn(str(other), err.getvalue())
        self.assertEqual((stuck.exists(), other.exists()), (True, False))

    def test_a_file_that_vanishes_during_the_removal_is_not_reported(self):
        folder = Path(tempfile.mkdtemp())
        root = self.old_root(folder)
        real_unlink = os.unlink

        def unlink(path, *args, **kw):
            real_unlink(path, *args, **kw)  # Another worktree's sweep got there first.
            raise FileNotFoundError(2, "No such file or directory", path)

        err = io.StringIO()
        with mock.patch.object(os, "unlink", unlink), contextlib.redirect_stderr(err):
            sweep(folder)
        self.assertEqual((root.exists(), err.getvalue()), (False, ""))

    def test_importing_isolation_sweeps_the_old_roots_in_the_temp_folder(self):
        folder = Path(tempfile.mkdtemp())
        old, fresh = folder / "workshop-tests-old", folder / "workshop-tests-fresh"
        for path in (old, fresh):
            path.mkdir()
        os.utime(old, (time.time() - DAY - 60,) * 2)
        code = f"import sys; sys.path.insert(0, {str(Path(__file__).parent)!r}); import isolation"
        subprocess.run([sys.executable, "-c", code], env={**os.environ, "TMPDIR": str(folder)}, check=True)
        self.assertEqual((old.exists(), fresh.exists()), (False, True))

    def test_no_test_module_leaves_its_undoing_to_a_module_cleanup(self):
        for module in sorted(Path(__file__).parent.glob("test_*.py")):
            nodes = ast.walk(ast.parse(module.read_bytes()))
            used = {getattr(node, key, None) for node in nodes for key in ("attr", "id", "name")}
            self.assertFalse(used & {"addModuleCleanup", "enterModuleContext"}, f"{module.name}: pytest never runs it, so use tearDownModule")

    def test_the_workshop_beside_the_tests_loads_ahead_of_one_on_the_python_path(self):
        tests = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as other:
            (Path(other) / "workshop").mkdir()
            (Path(other) / "workshop" / "__init__.py").write_text("")
            code = "import conftest, sys; assert 'workshop' not in sys.modules; import isolation; assert 'workshop' not in sys.modules; import workshop; print(workshop.__file__)"
            env = {**os.environ, "PYTHONPATH": os.pathsep.join((other, str(tests)))}
            got = subprocess.run([sys.executable, "-c", code], env=env, cwd=other, capture_output=True, text=True)
        self.assertEqual(got.stdout.strip(), str(tests.parent / "workshop" / "__init__.py"), got.stderr)

    def test_every_test_module_imports_isolation_first(self):
        bad = []
        for module in sorted(Path(__file__).parent.glob("test_*.py")):
            first = next((line for line in module.read_text(encoding="utf-8").splitlines() if line.startswith(("import ", "from "))), None)
            if first != "import isolation  # noqa: F401":
                bad.append(module.name)
        self.assertEqual(bad, [], f"import isolation first in: {', '.join(bad)}")

    def test_the_import_check_names_every_bad_file(self):
        folder = Path(tempfile.mkdtemp())
        bad = [folder / "test_late.py", folder / "test_none.py"]
        bad[0].write_text("import os\nimport isolation  # noqa: F401\n")
        bad[1].write_text("x = 1\n")
        with mock.patch.object(Path, "glob", return_value=bad), self.assertRaises(AssertionError) as raised:
            self.test_every_test_module_imports_isolation_first()
        for module in bad:
            self.assertIn(module.name, str(raised.exception))
