import isolation  # noqa: F401
import unittest

import test_engine_keeping as keeping
from fakes import Case
from workshop import profiles
from workshop.pipeline import load

BLOCK = "### F1 blocking: A fault\n\nIn a.py:1.\n\nVERDICT: CHANGES_NEEDED\n"
PASS = "VERDICT: PASS\n"
LICENCES = {"id": "licences", "stage": "Review", "kind": "agent", "prompt": "ai-review.md", "fresh": True, "read_only": True, "verdict": ["PASS", "CHANGES_NEEDED"], "then": {"CHANGES_NEEDED": {"goto": "build", "max": 2}}}
SIGN_OFF = {"id": "sign-off", "stage": "Review", "kind": "gate", "report": "security", "ask": "Do the licences hold?"}


class StepsOfTheRepoAfterAClashFix(Case):
    """A step between `security` and `open-pr` still runs on reworked code, and the unchecked fix waits for `ci`."""

    writes_notes = True
    RED, GREEN, BATS = keeping.WorkItemCi.RED, keeping.WorkItemCi.GREEN, keeping.WorkItemCi.BATS
    PARTLY = keeping.WorkItemCi.PARTLY
    start, at_ci, at_partly = keeping.WorkItemCi.start, keeping.WorkItemCi.at_ci, keeping.WorkItemCi.at_partly
    clashing, later, resolved, qa_passes = keeping.WorkItemCi.clashing, keeping.WorkItemCi.later, keeping.WorkItemCi.resolved, keeping.WorkItemCi.qa_passes

    def clash_fixed(self, step):
        """At the `qa` of a conflict fix, with the reviews passed on the code before it."""
        run = self.clashing()
        cell = profiles.build("M-medium", profiles.shipped()["M-medium"])
        after = run.index_of("ai-review") + 1
        run.pipeline["steps"][after:after] = [next(s for s in cell["steps"] if s["id"] == "security"), dict(step), next(s for s in load("ticket")["steps"] if s["id"] == "pr-text")]
        run.step += 3
        run.reads = {"ai-review": ["before", "PASS"], "security": ["before", "PASS"]}
        self.engine.store.save(run)
        self.tools.tree = "merged"
        self.tools.touched = lambda work, before, after: [] if before == after else ["a.py"]
        self.pushes = self.tools.pushes
        return self.resolved(self.later(run))

    def says(self, run, step, report=PASS):
        self.assertEqual(run.current["id"], step, run.reason)
        return self.finish_agent(run, run.step_agent or run.agent, step, report)

    def reads(self, run, first=PASS):
        return self.says(self.says(run, "ai-review", first), "security")

    def reworked(self, run):
        self.tools.tree = "reworked"
        return self.reads(self.qa_passes(self.says(run, "build", "Fixed.\n")))

    def blocked_on_the_fix(self, step):
        return self.reworked(self.reads(self.qa_passes(self.clash_fixed(step)), BLOCK))

    def sent_back_from_the_fix(self, step):
        run = self.clash_fixed(step)
        self.engine._park(run, "qa ran past its time limit.", "broken")
        return self.reworked(self.engine.retry(run, to="build"))

    def reaches_ci(self, run):
        self.assertEqual((run.stands, run.current["id"]), ("working", "ci"), run.reason)
        ids = [s["id"] for s in run.pipeline["steps"]]
        self.assertNotIn("fix-conflict", ids)
        opened = [e for e in self.engine.store.events(run) if e["type"] == "step" and e["step"] == "open-pr"]
        self.assertEqual(len(opened), 1)
        self.assertEqual(len([a for a, _ in self.tools.prompts if "fix-conflict" in a]), 1)

    def test_a_review_of_the_repo_reads_the_rework(self):
        for way in (self.blocked_on_the_fix, self.sent_back_from_the_fix):
            with self.subTest(way.__name__):
                self.setUp()
                run = getattr(self, way.__name__)(LICENCES)
                self.assertEqual(self.tools.pushes, self.pushes)
                self.reaches_ci(self.says(run, "licences"))

    def test_a_gate_of_the_repo_waits_on_the_rework(self):
        for way in (self.blocked_on_the_fix, self.sent_back_from_the_fix):
            with self.subTest(way.__name__):
                self.setUp()
                run = getattr(self, way.__name__)(SIGN_OFF)
                self.assertEqual((run.stands, run.current["id"], self.tools.pushes), ("wait", "sign-off", self.pushes), run.reason)
                self.reaches_ci(self.engine.approve(run))

    def test_where_names_the_step_the_engine_takes(self):
        run = self.qa_passes(self.clash_fixed(LICENCES))
        run = self.says(run, "ai-review")
        where = self.engine.store.files(run) / "where.md"
        self.assertIn("- PASS: goes on to licences", where.read_text(encoding="utf-8"))
        run = self.says(run, "security")
        self.assertIn("- PASS: goes on to ci", where.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
