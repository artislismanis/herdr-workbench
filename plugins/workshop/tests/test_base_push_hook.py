"""The `pre-push` hook of a run's worktree. Git says which branch a push would write, so how the push is typed makes no difference."""

import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.shell import ToolError  # noqa: E402
from workshop.tools import Tools  # noqa: E402

BRANCH = "workshop/K-1"


def git(folder, *args, check=True):
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True)
    if check and done.returncode:
        raise AssertionError(f"git {args}: {done.stderr}")
    return done


def hook(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{text}\n")
    path.chmod(0o755)


class Hook(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.remote, self.main, self.work, self.ran = root / "remote.git", root / "main", root / "work", root / "ran"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.main)], check=True)
        for name, value in (("user.email", "a@example.com"), ("user.name", "A")):
            git(self.main, "config", name, value)
        git(self.main, "commit", "-q", "--allow-empty", "-m", "first")
        git(self.main, "remote", "add", "origin", str(self.remote))
        git(self.main, "push", "-q", "origin", "main", "main:develop")
        git(self.main, "worktree", "add", "-q", "-b", BRANCH, str(self.work))
        git(self.work, "commit", "-q", "--allow-empty", "-m", "the run's own")
        self.first = self.at("main")

    def keep(self):
        with mock.patch("workshop.tools.BASES", ["develop"]):
            Tools().keep_settings(self.work, base="main")

    def at(self, branch):
        return git(self.remote, "rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False).stdout.strip()

    def shell(self, script, folder=None):
        return subprocess.run(["sh", "-c", script], cwd=folder or self.work, capture_output=True, text=True)

    def assert_refused(self, script, branch="main"):
        done = self.shell(script)
        self.assertNotEqual(done.returncode, 0, script)
        self.assertIn(f"refused a push to {branch}", done.stderr)
        self.assertEqual(self.at(branch), self.first, script)

    def test_a_config_locked_for_a_moment_does_not_stop_the_start(self):
        lock = self.main / ".git" / "config.lock"
        lock.touch()
        release = threading.Timer(0.5, lock.unlink)
        release.start()
        self.addCleanup(release.join)
        self.keep()
        self.assert_refused("git push origin HEAD:main")

    def test_a_push_to_a_base_branch_is_refused_however_it_is_typed(self):
        self.keep()
        for script in (
            "git push origin HEAD:main",
            "b=main; git push origin HEAD:$b",
            "(git push origin HEAD:refs/heads/main)",
            "git push -f origin +HEAD:main",
            "git push origin :main",
            "git push origin --delete main",
            f"git branch -f main HEAD 2>/dev/null || git update-ref refs/heads/main HEAD; git push --all origin",
            "git -c push.default=upstream -c branch.workshop/K-1.remote=origin -c branch.workshop/K-1.merge=refs/heads/main push",
        ):
            with self.subTest(script=script):
                self.assert_refused(script)
        self.assert_refused("git push origin HEAD:develop", "develop")

    def test_the_branch_of_the_run_and_the_main_checkout_still_push(self):
        self.keep()
        done = self.shell(f"git push -u origin {BRANCH}")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.at(BRANCH), git(self.work, "rev-parse", "HEAD").stdout.strip())
        git(self.main, "commit", "-q", "--allow-empty", "-m", "yours")
        git(self.main, "push", "-q", "origin", "main")
        self.assertNotEqual(self.at("main"), self.first)

    def test_a_repo_made_elsewhere_has_no_hook(self):
        self.keep()
        other = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(other)], check=True)
        self.assertEqual(git(other, "config", "--get", "core.hooksPath", check=False).stdout, "")

    def assert_the_repo_hooks_run(self, folder):
        for name in ("pre-commit", "pre-push"):
            hook(folder / name, f'echo "{name} $1" >>"{self.ran}"; cat >>"{self.ran}"')
        self.keep()
        self.keep()  # over itself, as at the next agent start
        git(self.work, "commit", "-q", "--allow-empty", "-m", "more")
        done = self.shell(f"git push origin {BRANCH}")
        self.assertEqual(done.returncode, 0, done.stderr)
        ran = self.ran.read_text()
        self.assertIn("pre-commit", ran)
        self.assertIn("pre-push origin", ran)
        self.assertIn(f"refs/heads/{BRANCH}", ran)  # the lines git gave ours reach theirs
        hook(folder / "pre-push", "exit 7")
        self.assertNotEqual(self.shell(f"git push origin {BRANCH}:other").returncode, 0)

    def test_the_hooks_of_the_repo_still_run(self):
        self.assert_the_repo_hooks_run(self.main / ".git" / "hooks")

    def test_so_do_those_in_a_folder_the_repo_names(self):
        git(self.main, "config", "core.hooksPath", ".husky")
        self.assert_the_repo_hooks_run(self.work / ".husky")
        self.assertEqual(git(self.main, "config", "core.hooksPath").stdout.strip(), ".husky")

    def test_a_run_under_way_gets_it_when_its_next_agent_starts(self):
        self.assertEqual(git(self.work, "config", "--get", "core.hooksPath", check=False).stdout, "")
        real = subprocess.run

        def run(*args, **options):
            return "" if args[0] == "herdr" else real(args, capture_output=True, text=True, check=True, **options).stdout

        with mock.patch("workshop.tools.run", side_effect=run), mock.patch("workshop.tools.permission_mode", return_value="auto"):
            Tools().start_agent("a", "p1", Path("/runs/x"), work=self.work, base="main", flag=Path(tempfile.mkdtemp()) / "a.json")
        self.assert_refused("git push origin HEAD:main")

    def test_one_that_cant_be_put_in_place_is_reported(self):
        git(self.main, "config", "extensions.worktreeConfig", "true")
        git(self.work, "config", "--worktree", "core.hooksPath", ".mine")
        with self.assertRaisesRegex(ToolError, "push hook isn't in"):
            self.keep()


if __name__ == "__main__":
    unittest.main()
