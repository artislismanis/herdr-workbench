import isolation  # noqa: F401
import contextlib
import io
import unittest

from fakes import Case
from workshop import shell
from workshop.features.status import show_status
from workshop.pipeline import load
from workshop.store import Run


class StoppedDuringTheWait(Case):
    def test_status_gives_why_a_run_held_while_the_limit_held_it(self):
        work_item = self.source.get

        def refused(key):
            raise shell.Limited("gh issue failed: GraphQL: API rate limit already exceeded")

        self.source.get = refused
        run = self.start()
        self.assertEqual(run.stands, "working", run.reason)
        self.source.get = work_item
        self.engine.save(Run(repo="repo", key="DE-0", repo_path=str(self.root), base="main", pipeline=load("ticket"), landed="closed", stands="finished"))
        run.below = "DE-0"
        self.engine.restack(run)
        self.assertEqual(run.stands, "stop")
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            show_status(self.engine, {"repos": {}})
        self.assertIn(run.reason, said.getvalue())


if __name__ == "__main__":
    unittest.main()
