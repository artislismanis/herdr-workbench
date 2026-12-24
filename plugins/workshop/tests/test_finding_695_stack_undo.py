"""A step in a stack that undoes a file of the PR below has changed it: features/diff_rules.md."""

import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fakes import Case  # noqa: E402
from test_diff_rules import rule  # noqa: E402
from workshop.features import diff_rules  # noqa: E402
from workshop.tools import Tools  # noqa: E402


class StackUndo(Case):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)

    def git(self, *words):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *words], cwd=self.repo, check=True, capture_output=True)

    def commit(self, name, text):
        path = self.repo / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", name)

    def test_a_file_put_back_to_the_foot_of_the_stack_is_a_hit(self):
        self.git("init", "-qb", "main")
        self.commit(".workshop/diff-rules.toml", rule("refuse", paths=["m/**"]))
        self.commit("m/old.sql", "root")
        self.git("checkout", "-qb", "below")
        self.commit("m/new.sql", "below")
        self.commit("m/old.sql", "below")
        self.git("checkout", "-qb", "work")
        for branch in ("main", "below"):
            self.git("update-ref", f"refs/remotes/origin/{branch}", branch)
        run = self.start()
        run.repo_path = run.worktree = str(self.repo)
        run.base, step = "below", {"id": "implement"}
        with mock.patch.object(self.engine, "tools", Tools()), mock.patch.object(self.engine, "_root_base", return_value="main"):
            run.rules_from = diff_rules.begin(self.engine, run, step)
            (self.repo / "m/new.sql").unlink()
            (self.repo / "m/old.sql").write_text("root")
            hits = diff_rules.find(self.engine, run, step)
        self.assertEqual(sorted(path for hit in hits for path in hit.paths), ["m/new.sql", "m/old.sql"])


if __name__ == "__main__":
    unittest.main()
