import isolation  # noqa: F401
import unittest
from unittest import mock

from test_engine_proof_hidden import ENTRIES, TASKS, Hidden
from workshop import hidden
from workshop.engine_base import Park


class UnwrittenSet(Hidden):
    def stopped_at_proof(self):
        run = self.to_proof()
        run.status, run.reason = "parked", "The proof stopped."
        self.engine.save(run)
        return run

    def test_a_pass_at_the_writer_finishes_only_a_set_that_this_writing_made(self):
        run = self.engine.retry(self.stopped_at_proof(), "The design changed.", to="acceptance-tests")
        run = self.finish_agent(run, run.step_agent, "acceptance-tests", "## Needs you\nWhich name?\nVERDICT: BLOCKED\n")
        self.assertEqual(run.status, "parked", run.reason)
        run = self.build(self.engine.accept(run))
        run.status, run.reason = "parked", "Stopped again."
        self.engine.save(run)
        run = self.engine.retry(run, "Once more.", to="acceptance-tests")
        self.write_tests(ENTRIES)
        self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")
        said = hidden.changes(self.kept() / "hidden-tests", TASKS)
        self.assertIn("Hidden test kept: A locked account is refused.", said, "an empty set was kept as the last one")

        self.setUp()
        run = self.stopped_at_proof()
        (self.kept() / "tasks.md").write_text(TASKS.replace("A locked account is refused.", "A new first line."), encoding="utf-8")
        with mock.patch.object(type(self.engine), "_guard_hooks", side_effect=Park("The hooks changed.")):
            run = self.engine.retry(run, "The plan changed.", to="acceptance-tests")
        self.assertEqual(run.status, "parked", run.reason)
        self.engine.accept(run)
        plan = (self.kept() / "hidden-tests" / "plan.md").read_text(encoding="utf-8")
        self.assertEqual(hidden.done_lines(plan)[0], "A locked account is refused.", "the old set took the new plan")


if __name__ == "__main__":
    unittest.main()
