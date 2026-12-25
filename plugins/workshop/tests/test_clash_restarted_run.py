"""No clash fix starts while a restarted run of the PR's work item is at work: docs/how-to/review-a-pr.md, "Keeping a PR green"."""

import isolation  # noqa: F401
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import __main__ as cli  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.store import Run  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case, FakeSource, to_draft  # noqa: E402

URL = "https://github.com/o/r/pull/9"


class PrSource(FakeSource):
    def details(self, key):
        return {"baseRefName": "main", "headRefName": "workshop/DE-1"}


class Restarted(Case):
    def test_it_refuses_while_a_restarted_run_of_the_prs_work_item_is_at_work(self):
        self.tools.pr = URL
        for patch in (
            mock.patch("workshop.launch.github_repo", return_value="o/r"),
            mock.patch("workshop.launch.CiSource", return_value=PrSource()),
            mock.patch("workshop.launch.tag_cell", return_value=""),
            mock.patch.object(Engine, "advance", lambda engine, run: run),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.engine.store.save(Run(repo="repo", key="DE-1", repo_path=str(self.root), base="main", pipeline=to_draft(), stands="finished", pr=URL, branch="workshop/DE-1", worktree=str(self.root)))
        again = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)  # `workshop start repo DE-1 --restart`
        self.assertEqual((again.stands, again.branch, again.worktree), ("working", "workshop/DE-1", str(self.root)))
        settings = self.root / "config.toml"
        settings.write_text(f'[repos.repo]\npath = "{self.root}"\n', encoding="utf-8")
        said = io.StringIO()
        with mock.patch.dict("os.environ", {"WORKSHOP_CONFIG": str(settings), "XDG_STATE_HOME": str(self.root)}), cli_patch("Engine", return_value=self.engine), contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = cli.main(["fix-conflict", URL])
        self.assertEqual((code, [run.key for run in self.engine.store.all() if run.resolving]), (1, []), said.getvalue())


if __name__ == "__main__":
    unittest.main()
