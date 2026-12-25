import isolation  # noqa: F401
import unittest

import test_engine_keeping as keeping


class ClashQaRounds(keeping.Case):
    writes_notes = True
    BATS, GREEN, RED = keeping.WorkItemCi.BATS, keeping.WorkItemCi.GREEN, keeping.WorkItemCi.RED
    PARTLY = keeping.WorkItemCi.PARTLY
    start, at_ci, at_partly, later = keeping.WorkItemCi.start, keeping.WorkItemCi.at_ci, keeping.WorkItemCi.at_partly, keeping.WorkItemCi.later
    clashing, resolved, qa_passes = keeping.WorkItemCi.clashing, keeping.WorkItemCi.resolved, keeping.WorkItemCi.qa_passes

    def test_rounds_the_merge_used_are_not_charged_to_the_builds_qa(self):
        run = self.resolved(self.later(self.clashing()))
        for _ in range(2):
            (self.kept() / "qa.exit").write_text("1\n", encoding="utf-8")
            run = self.resolved(self.engine.advance(run))
        self.tools.behind = 1
        run = self.qa_passes(run)
        self.assertEqual((run.current["id"], run.phase), ("ci", "pushed"))
        self.tools.mergeable, self.tools.ci, self.tools.behind = "MERGEABLE", self.RED, 0
        run = self.later(run)
        self.assertEqual(run.current["id"], "build")
        run = self.finish_agent(run, run.step_agent or "ws-fd420d-de-1", "build")
        self.assertEqual(run.current["id"], "qa")
        (self.kept() / "qa.exit").write_text("1\n", encoding="utf-8")
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.current["id"]), ("working", "build"), run.reason)


if __name__ == "__main__":
    unittest.main()
