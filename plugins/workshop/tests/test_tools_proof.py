import isolation  # noqa: F401
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.proof import resolved, weakenings  # noqa: E402
from workshop.tools import Tools  # noqa: E402

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.test"]
BUGGY = "def add(a, b):\n    return a - b\n"
FIXED = "def add(a, b):\n    return a + b\n"  # the same size, as a stale bytecode cache would miss it
TEST = "import unittest\nfrom add import add\n\n\nclass Adds(unittest.TestCase):\n    def test_adds(self):\n        self.assertEqual(add(2, 3), 5)\n"


class BeforeTheBuild(unittest.TestCase):
    def test_the_copy_holds_the_code_from_before_the_branch_and_leaves_the_branch_alone(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work, into = Path(tmp.name) / "wt", Path(tmp.name) / "before"
        work.mkdir()

        def git(*args):
            return subprocess.run([*GIT, *args], cwd=work, capture_output=True, text=True, check=True).stdout

        git("init", "-q")
        (work / "add.py").write_text(BUGGY, encoding="utf-8")
        git("add", "-A")
        git("commit", "-qm", "base")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        Tools().export_before(work, "main", into)
        self.assertFalse(into.exists())  # nothing built yet
        (work / "add.py").write_text(FIXED, encoding="utf-8")
        git("commit", "-qam", "build")
        (work / "new.py").write_text("x = 1\n", encoding="utf-8")
        state = git("log", "--all", "--format=%H"), git("status", "--porcelain")
        Tools().export_before(work, "main", into)
        self.assertEqual([path.name for path in into.iterdir()], ["add.py"])
        self.assertEqual((into / "add.py").read_text(encoding="utf-8"), BUGGY)
        self.assertEqual((git("log", "--all", "--format=%H"), git("status", "--porcelain")), state)


class RedToGreen(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work, self.out = Path(tmp.name) / "wt", Path(tmp.name)
        self.work.mkdir()
        self.tools = Tools()
        self.git("init", "-q")
        self.write("add.py", BUGGY)
        self.write("gone.txt", "removed by the change\n")
        self.write("kept.log", "tracked, though ignored\n")
        self.write(".gitignore", "*.log\n.env\n")
        self.git("add", "-A")
        self.git("add", "-f", "kept.log")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD").strip()
        # The change: committed in part, the rest left uncommitted, as nothing is committed for the builder until open-pr.
        self.write("add.py", FIXED)
        self.git("rm", "-q", "gone.txt")
        self.git("commit", "-qam", "fix")
        self.write("tests_new/test_add.py", TEST)
        self.write("tests_new/__init__.py", "")
        self.write("kept.log", "changed by the change\n")
        self.write(".env", "SECRET=1\n")

    def git(self, *args):
        return subprocess.run([*GIT, *args], cwd=self.work, capture_output=True, text=True, check=True).stdout

    def write(self, name, text):
        (self.work / name).parent.mkdir(exist_ok=True)
        (self.work / name).write_text(text)

    def read(self, name):
        return (self.work / name).read_text() if (self.work / name).exists() else None

    def run_test(self):
        finished, output = self.out / "exit", self.out / "log"
        finished.unlink(missing_ok=True)
        env = {"TEST": "tests_new.test_add", "PYTHONDONTWRITEBYTECODE": "1"}
        self.tools.start_command(f'{sys.executable} -m unittest "$TEST"', self.work, output, finished, env=env)
        until = time.time() + 30
        while not (finished.exists() and finished.read_text().strip()) and time.time() < until:
            time.sleep(0.05)
        return finished.read_text().strip(), output.read_text()

    def state(self):
        return self.git("ls-files", "-s"), self.git("status", "--porcelain"), self.git("rev-parse", "HEAD")

    def trees(self, files=()):
        head = self.tools.proof_snapshot(self.work)
        base, _ = self.tools.base_tree(self.work, self.base, head, list(files))
        return head, base

    def test_a_tree_with_written_files_is_laid_and_taken_back(self):
        before, head = self.state(), self.tools.proof_snapshot(self.work)
        with_test = self.tools.with_files(self.work, head, {"findings/test_new.py": "new\r\n"})
        self.tools.lay_tree(self.work, head, with_test)
        self.assertEqual((self.work / "findings/test_new.py").read_bytes(), b"new\r\n")
        self.tools.lay_tree(self.work, with_test, head)
        self.assertIsNone(self.read("findings/test_new.py"))
        self.assertEqual((self.state(), self.tools.proof_snapshot(self.work)), (before, head))

    def test_bytecode_of_a_replaced_file_goes_unless_git_tracks_it(self):
        for name in ("ignored", "tracked"):
            self.write(f"{name}.py", BUGGY)
            self.write(f"__pycache__/{name}.cpython-313.pyc", "x")
        self.git("add", "-f", "__pycache__/tracked.cpython-313.pyc")
        before = self.tools.proof_snapshot(self.work)
        after = self.tools.with_files(self.work, before, {"ignored.py": FIXED, "tracked.py": FIXED})
        self.tools.lay_tree(self.work, before, after)
        self.assertEqual([path.name for path in (self.work / "__pycache__").iterdir()], ["tracked.cpython-313.pyc"])
        self.assertEqual(self.tools.proof_snapshot(self.work), after)

    def test_the_test_fails_at_the_base_and_passes_with_the_change_which_comes_back_whole(self):
        before = self.state()
        head = self.tools.proof_snapshot(self.work)
        base, missing = self.tools.base_tree(self.work, self.base, head, ["tests_new/test_add.py", "tests_new/__init__.py"])
        self.assertEqual(missing, [])
        self.assertEqual(self.tools.in_the_way(self.work, head, base), [])
        self.tools.lay_tree(self.work, head, base)
        self.assertEqual((self.read("add.py"), self.read("gone.txt"), self.read("kept.log")), (BUGGY, "removed by the change\n", "tracked, though ignored\n"))
        self.assertEqual((self.read("tests_new/test_add.py"), self.read(".env")), (TEST, "SECRET=1\n"))
        code, output = self.run_test()
        self.assertEqual(code, "1", output)
        self.assertIn("AssertionError: -1 != 5", output)
        self.assertEqual(self.tools.kept_edits(self.work, base, head), [])
        self.tools.lay_tree(self.work, base, head)
        self.assertEqual(self.tools.proof_snapshot(self.work), head)
        self.assertEqual((self.read("add.py"), self.read("gone.txt"), self.read("kept.log"), self.read(".env")), (FIXED, None, "changed by the change\n", "SECRET=1\n"))
        code, output = self.run_test()
        self.assertEqual(code, "0", output)
        self.assertEqual(self.state(), before)

    def test_files_new_to_the_change_go_at_the_base_and_their_folder_with_them(self):
        head, base = self.trees()
        self.tools.lay_tree(self.work, head, base)
        self.assertFalse((self.work / "tests_new").exists())
        self.tools.lay_tree(self.work, base, head)
        self.assertEqual(self.read("tests_new/test_add.py"), TEST)

    def test_an_edit_made_while_the_base_is_laid_can_be_got_back_after_the_restore(self):
        head, base = self.trees()
        self.tools.lay_tree(self.work, head, base)
        self.write("add.py", "edited on the base\n")
        self.write("tests_new/test_add.py", "new where the base has none\n")
        (self.work / "gone.txt").unlink()
        kept = dict(self.tools.kept_edits(self.work, base, head))
        self.assertEqual(sorted(kept), ["add.py", "gone.txt", "tests_new/test_add.py"])
        self.assertEqual(kept["gone.txt"], "")
        self.tools.lay_tree(self.work, base, head)
        self.assertEqual(self.read("add.py"), FIXED)
        self.assertEqual(self.git("cat-file", "-p", kept["add.py"]), "edited on the base\n")
        self.assertEqual(self.git("cat-file", "-p", kept["tests_new/test_add.py"]), "new where the base has none\n")

    def test_line_endings_git_converts_and_links_arent_edits(self):
        self.git("config", "core.autocrlf", "true")
        (self.work / "link").symlink_to("add.py")
        head, base = self.trees()
        self.assertEqual(self.tools.in_the_way(self.work, head, base), [])
        self.tools.lay_tree(self.work, head, base)
        self.assertEqual(self.tools.kept_edits(self.work, base, head), [])

    def in_the_way(self):
        return self.tools.in_the_way(self.work, *self.trees())

    def test_what_the_change_holds_is_never_in_the_way(self):
        self.assertEqual(self.in_the_way(), [])

    def test_an_ignored_file_where_the_base_has_one_is_in_the_way_and_left_alone(self):
        self.git("rm", "-q", "--cached", "add.py")
        self.write(".gitignore", "*.log\n.env\nadd.py\n")
        self.write("add.py", "my own\n")
        self.assertEqual(self.in_the_way(), ["add.py"])
        self.assertEqual(self.read("add.py"), "my own\n")

    def test_an_edit_git_was_told_to_overlook_is_in_the_way(self):
        self.git("update-index", "--skip-worktree", "add.py")
        self.write("add.py", "my own settings\n")
        self.assertEqual(self.in_the_way(), ["add.py"])

    def test_an_ignored_file_where_the_base_needs_a_folder_or_inside_one_it_needs_gone_is_in_the_way(self):
        self.write("conf/a.txt", "a\n")
        self.write("build", "b\n")
        self.git("add", "conf", "build")
        self.git("commit", "-qm", "more base")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.git("rm", "-rq", "conf", "build")
        self.write(".gitignore", "*.log\n.env\nconf\n")
        self.write("conf", "mine\n")
        self.write("build/out.log", "mine too\n")
        self.assertEqual(self.in_the_way(), ["build/out.log", "conf"])

    def test_a_listed_file_the_change_doesnt_have_is_missing(self):
        head = self.tools.proof_snapshot(self.work)
        _, missing = self.tools.base_tree(self.work, self.base, head, ["no/such.py", "../outside.py", "/etc/hosts", ".env"])
        self.assertEqual(missing, ["no/such.py", "../outside.py", "/etc/hosts", ".env"])

    def test_a_command_is_running_until_its_gone(self):
        done = subprocess.Popen(["true"])
        done.wait()
        self.assertEqual((self.tools.running(os.getpid()), self.tools.running(done.pid)), (True, False))

    def test_check_changes_names_committed_check_config(self):
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        self.write("pyproject.toml", "[tool.ruff]\n")
        self.git("add", "pyproject.toml")
        self.git("commit", "-qm", "config")
        self.assertEqual(self.tools.check_changes(self.work, "main"), ["pyproject.toml"])

    def commit(self, files):
        for name, text in files.items():
            self.write(name, text)
        self.git("add", *files)
        self.git("commit", "-qm", "more")
        return self.git("rev-parse", "HEAD").strip()

    def test_a_pyproject_or_setup_cfg_counts_only_where_a_check_section_differs(self):
        project = '[project]\ndependencies = []\n[tool.poetry.group.test.dependencies]\npytest = "8"\n[tool.pytest.ini_options]\naddopts = "-q"\n[tool.coverage.run]\nbranch = true\n'
        setup = "[metadata]\nname = a\n[flake8]\nmax-line-length = 100\n"
        old = self.commit({"pyproject.toml": project, "setup.cfg": setup, "sub/setup.cfg": setup})
        self.commit({"pyproject.toml": project.replace("[]", '["x"]').replace('"8"', '"9"'), "setup.cfg": setup.replace("= a", "= b")})
        self.assertEqual(self.tools.check_edits(self.work, old), [])
        for changed in (project.replace("-q", "-x"), project.replace("true", "false"), project + "[tool.mypy]\n", "not toml ["):
            with self.subTest(changed=changed):
                self.commit({"pyproject.toml": changed})
                self.assertEqual(self.tools.check_edits(self.work, old), ["pyproject.toml"])
        self.commit({"pyproject.toml": project})
        for changed in (setup.replace("100", "200"), setup + "[mypy-a.*]\n", setup + "[coverage:run]\n", "no section\n"):
            with self.subTest(changed=changed):
                self.commit({"setup.cfg": changed})
                self.assertEqual(self.tools.check_edits(self.work, old), ["setup.cfg"])
        self.commit({"setup.cfg": setup})
        self.git("rm", "-q", "sub/setup.cfg")
        self.git("commit", "-qm", "gone")
        self.assertEqual(self.tools.check_edits(self.work, old), ["sub/setup.cfg"])

    def test_test_edits_reads_uncommitted_edits_to_files_the_base_has_only(self):
        self.write("tests_new/test_old.py", TEST)
        self.git("add", "tests_new/test_old.py")
        self.git("commit", "-qm", "an existing test")
        fork = self.git("rev-parse", "HEAD").strip()
        self.write("tests_new/test_old.py", TEST + "        time.sleep(1)\n")
        self.write("tests_new/test_new.py", "time.sleep(2)\n")
        self.git("add", "tests_new/test_new.py")
        self.git("config", "diff.mnemonicprefix", "true")
        self.assertEqual([added for added, _ in weakenings(self.tools.test_edits(self.work, fork))], ["tests_new/test_old.py: time.sleep(1)"])

    def commit_tests(self, message, **files):
        for name, text in files.items():
            self.write(f"tests_new/test_{name}.py", text)
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD").strip()

    def test_a_resolutions_own_weakenings_are_found_in_files_only_one_side_has(self):
        theirs = TEST + "        time.sleep(9)\n"  # each side's own, which the merge brings in
        self.commit_tests("shared", shared=TEST, moved=TEST * 3)
        self.git("checkout", "-qb", "feature")
        self.git("mv", "tests_new/test_moved.py", "tests_new/test_renamed.py")
        branch = self.commit_tests("branch's", branch=theirs)
        self.git("checkout", "-q", "-")
        base = self.commit_tests("base's", base=theirs, moved=TEST * 3 + "        time.sleep(8)\n")
        self.git("checkout", "-q", "feature")
        self.git("merge", "-q", "--no-edit", base)
        for name in ("shared", "branch", "base"):
            with (self.work / f"tests_new/test_{name}.py").open("a") as file:
                file.write(f"        time.sleep(1)  # {name}\n")
        self.write("tests_new/test_new.py", "time.sleep(2)\n")
        self.git("add", "-A")

        found = resolved(*(self.tools.test_edits(self.work, ref, added=True) for ref in (branch, base)))

        self.assertEqual(sorted(line for line, _ in found), [f"tests_new/test_{name}.py: time.sleep(1)  # {name}" for name in ("base", "branch", "shared")])


class HiddenCopies(unittest.TestCase):
    """The real git reads behind laying and taking out a hidden test."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work, self.folder = Path(tmp.name) / "wt", Path(tmp.name) / "tree"
        self.tools = Tools()
        for name, text in (("tests/test_fixed.py", "the agent's fix\n"), ("tests/test_same.py", "hidden\n"), ("tests/test_new.py", "hidden\n")):
            for root in (self.work, self.folder):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text("hidden\n" if root == self.folder else text)
        (self.work / "tests/test_new.py").unlink()
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-qm", "fix")

    def git(self, *args):
        return subprocess.run([*GIT, *args], cwd=self.work, capture_output=True, text=True, check=True).stdout

    def test_a_committed_file_is_the_same_or_differs_from_the_hidden_copy(self):
        paths = ["tests/test_fixed.py", "tests/test_same.py", "tests/test_new.py"]
        self.assertEqual(self.tools.committed(self.work, self.folder, paths), (["tests/test_same.py"], ["tests/test_fixed.py"]))

    def test_a_matching_file_edited_on_disk_is_neither_same_nor_different(self):
        (self.work / "tests/test_same.py").write_text("edited\n")
        self.assertEqual(self.tools.committed(self.work, self.folder, ["tests/test_same.py"]), ([], []))

    def test_taking_out_the_copies_leaves_git_status_clean(self):
        for name in ("tests/test_same.py", "tests/test_new.py"):
            shutil.copyfile(self.folder / name, self.work / name)
        self.assertEqual(self.tools.unlay(self.work, self.folder, ["tests/test_same.py", "tests/test_new.py"]), [])
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual((self.work / "tests/test_same.py").read_text(), "hidden\n")

    def test_an_uncommitted_edit_at_a_laid_path_is_left_and_named(self):
        for name in ("tests/test_same.py", "tests/test_new.py", "tests/test_fixed.py"):
            shutil.copyfile(self.folder / name, self.work / name)
        (self.work / "tests/test_same.py").write_text("the agent's edit\n")
        (self.work / "tests/test_new.py").write_text("the agent's new file\n")
        left = self.tools.unlay(self.work, self.folder, ["tests/test_same.py", "tests/test_new.py", "tests/test_fixed.py"])
        self.assertEqual(left, ["tests/test_same.py", "tests/test_new.py"])
        self.assertEqual((self.work / "tests/test_same.py").read_text(), "the agent's edit\n")
        self.assertEqual((self.work / "tests/test_new.py").read_text(), "the agent's new file\n")
        self.assertEqual((self.work / "tests/test_fixed.py").read_text(), "the agent's fix\n")

    def test_a_folder_at_a_laid_path_is_left_with_what_it_holds(self):
        (self.work / "tests/test_same.py").unlink()
        (self.work / "tests/test_same.py").mkdir()
        (self.work / "tests/test_same.py/x.txt").write_text("the agent's file\n")
        left = self.tools.unlay(self.work, self.folder, ["tests/test_same.py"])
        self.assertEqual(left, ["tests/test_same.py"])
        self.assertEqual((self.work / "tests/test_same.py/x.txt").read_text(), "the agent's file\n")


if __name__ == "__main__":
    unittest.main()
