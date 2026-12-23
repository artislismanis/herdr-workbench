import isolation  # noqa: F401
import contextlib
import io
import unittest

from fakes import Case
from workshop import shell
from workshop.features.status import show_status
from workshop.pipeline import load
from workshop.store import Run


class ParkedDuringTheWait(Case):
    def test_status_gives_why_a_run_parked_while_the_limit_held_it(self):
        ticket = self.source.get

        def refused(key):
            raise shell.Limited("gh issue failed: GraphQL: API rate limit already exceeded")

        self.source.get = refused
        run = self.start()
        self.assertEqual(run.status, "running", run.reason)
        self.source.get = ticket
        self.engine.save(Run(repo="repo", key="DE-0", repo_path=str(self.root), base="main", pipeline=load("ticket"), landed="closed", status="done"))
        run.below = "DE-0"
        self.engine.restack(run)
        self.assertEqual(run.status, "parked")
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            show_status(self.engine, {"repos": {}})
        self.assertIn(run.reason, said.getvalue())


if __name__ == "__main__":
    unittest.main()
