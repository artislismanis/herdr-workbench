"""The watch fixes a required check that fails after a run finished with an optional one red."""
import isolation  # noqa: F401
import contextlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.__main__ import watch_prs  # noqa: E402
import test_engine_keeping as keeping  # noqa: E402
import test_optional_checks as optional  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case  # noqa: E402


class RequiredRedLater(Case):
    writes_notes = True
    at_ci, later = keeping.WorkItemCi.at_ci, keeping.WorkItemCi.later
    start, seen = optional.OptionalChecks.start, optional.OptionalChecks.seen

    def test_the_watch_starts_a_fix_for_it(self):
        self.tools.required = ["test"]
        run = self.seen(optional.NEEDED, optional.RED, run=self.seen(optional.NEEDED, optional.RED))
        self.assertEqual(run.stands, "finished")
        # The same commit, such as a job that only runs once the PR is ready.
        self.tools.ci = [optional.check("test", "FAILURE"), optional.RED]
        self.tools.statuses[run.agent] = "idle"
        cfg = {"repos": {"repo": {"watch": True, "path": str(self.root)}}}
        with cli_patch("begin_fix_ci") as fix, contextlib.redirect_stdout(io.StringIO()):
            watch_prs(self.engine, cfg)
        self.assertEqual(fix.call_count, 1)


if __name__ == "__main__":
    unittest.main()
