import isolation  # noqa: F401
import unittest

from fakes import Case, to_draft
from workshop.engine_base import CI_SETTLE
from workshop.pipeline import prompt_text

PASSING = "| Keeps the lines | pass | `test_keeps` |\n| Says so | unverified | — |"
REVIEW = "## Findings\n\n## Needs you\n\nVERDICT: PASS\n"


def built(rows=PASSING):
    return f"## Acceptance criteria\n\n| Criterion | Status | Evidence |\n|---|---|---|\n{rows}\n\n## How to revert\n\nRevert the squash commit.\n"


class Table(Case):
    def to_proof(self, report=None):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof"), self.source)
        run = self.finish_agent(run, "ws-de-1", "tasks", "VERDICT: READY\n")
        return self.finish_agent(run, run.step_agent, "implement", built() if report is None else report)

    def file(self, name):
        return (self.kept() / name).read_text(encoding="utf-8")

    def sent_back(self, rows):
        """What the proof said, having sent this table's report back to the builder."""
        run = self.to_proof(built(rows))
        self.assertEqual((run.current["id"], run.status), ("implement", "running"))
        self.assertIn("The proof of the change didn't stand", self.tools.prompts[-1][1])
        self.assertIn(str(self.kept() / "proof.md"), self.tools.prompts[-1][1])
        self.assertIn("VERDICT: FAILED", self.file("proof.md"))
        return self.file("proof.md")

    def test_a_report_without_the_table_is_sent_back(self):
        run = self.to_proof("Done.")
        self.assertEqual(run.current["id"], "implement")
        self.assertIn("has no table", self.file("proof.md"))
        self.assertFalse((self.kept() / "evidence.md").exists())

    def test_a_fail_row_is_sent_back_and_parks_after_two_rounds(self):
        failing = "| Keeps the lines | fail | `test_keeps` |"
        self.assertIn("Keeps the lines: the row says fail.", self.sent_back(failing))
        run = self.engine.store.load("repo", "DE-1")
        run = self.finish_agent(run, run.step_agent, "implement", built(failing))
        run = self.finish_agent(run, run.step_agent, "implement", built(failing))
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        self.assertIn("after 2 rounds", run.reason)

    def test_a_pass_with_no_evidence_is_sent_back(self):
        self.assertIn("Keeps the lines: a pass needs evidence.", self.sent_back("| Keeps the lines | pass | — |"))

    def test_an_unknown_status_is_sent_back(self):
        self.assertIn("the status is done", self.sent_back("| Keeps the lines | done | `test_keeps` |"))

    def test_a_good_table_moves_on_with_evidence_and_no_verdicts(self):
        run = self.to_proof()
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("Result: the acceptance criteria table stands.", self.file("proof.md"))
        evidence = self.file("evidence.md")
        self.assertIn("| Keeps the lines | `test_keeps` |", evidence)
        self.assertIn("| Says so | none given |", evidence)
        self.assertNotRegex(evidence, r"\|\s*(pass|fail|unverified)\s*\|")
        self.assertNotIn("Status", evidence)
        self.assertIn("evidence.md", self.tools.prompts[-1][1])
        logged = [e for e in self.engine.store.events(run) if e["type"] == "proof"]
        self.assertEqual([e["unverified"] for e in logged], [1])

    def test_an_unverified_row_is_shown_to_you_once_and_sends_nothing_back(self):
        run = self.to_proof()
        run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        review = self.file("ai-review.md")
        self.assertIn("- Unverified: Says so", review)
        self.assertNotIn("Unverified: Keeps the lines", review)
        self.assertTrue(review.rstrip().endswith("VERDICT: PASS"))
        self.engine._say_unverified(run, next(s for s in run.pipeline["steps"] if s["id"] == "ai-review"))
        self.assertEqual(self.file("ai-review.md"), review)
        self.assertIn("- Unverified: Says so", self.engine.handover(run))
        self.assertEqual((run.status, self.tools.created), ("done", 1))

    def test_a_re_review_gets_the_disputes_without_the_verdicts(self):
        run = self.to_proof()
        blocking = "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n"
        run = self.finish_agent(run, run.step_agent, "ai-review", blocking)
        self.assertFalse((self.kept() / "disputed.md").exists())
        run = self.finish_agent(run, run.step_agent, "implement", built() + "\n## Disputed\n\n- F1: the caller keeps them\n")
        self.assertEqual(run.current["id"], "ai-review")
        self.assertEqual(self.file("disputed.md"), "## Disputed\n\n- F1: the caller keeps them\n")
        sent = self.tools.prompts[-1][1]
        self.assertIn(str(self.kept() / "disputed.md"), sent)
        self.assertNotIn("implement.md", sent)

    def test_the_reviewer_gets_the_departures_without_the_verdicts(self):
        said = "\n## Departures\n\n- S3: a second parser, because the first can't stream.\n"
        run = self.to_proof(built() + said)
        self.assertEqual(self.file("departures.md"), said.lstrip())
        self.assertNotIn("implement.md", self.tools.prompts[-1][1])
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        (self.kept() / "departures.md").write_text("Stale.")
        run = self.finish_agent(run, run.step_agent, "implement", built() + said.replace("S3", "S2"))
        self.assertEqual(run.current["id"], "ai-review")
        self.assertIn("- S2:", self.file("departures.md"))
        run = self.finish_agent(run, run.step_agent, "ai-review", "## Findings\n\n### F1 blocking: Lines are lost\n\nVERDICT: CHANGES_NEEDED\n")
        self.finish_agent(run, run.step_agent, "implement", built())
        self.assertFalse((self.kept() / "departures.md").exists())

    def test_a_ci_fix_round_is_told_to_keep_the_table(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("proof", "ci"), self.source)
        run = self.finish_agent(run, "ws-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "implement", built())
        run = self.finish_agent(run, run.step_agent, "ai-review", REVIEW)
        self.tools.ci = [{"name": "test", "state": "FAILURE", "link": "https://ci.test/1"}]
        self.now += CI_SETTLE + 1
        run = self.engine.advance(run)
        self.assertEqual(run.current["id"], "implement")
        sent = self.tools.prompts[-1][1]
        self.assertIn("has `## Acceptance criteria` and `## How to revert`, both sections too", sent)
        self.assertIn(str(self.kept() / "implement-1.md"), sent)  # the report it carries them over from
        run = self.finish_agent(run, run.step_agent, "implement", built() + "\nVERDICT: RERUN\n")
        self.assertNotEqual(run.current["id"], "implement")
        self.assertNotIn("proof", run.loops)
        self.assertEqual(len([e for e in self.engine.store.events(run) if e["type"] == "proof"]), 2)

    def test_the_copilot_fix_is_told_to_keep_the_table(self):
        self.assertIn("has `## Acceptance criteria` and `## How to revert`, both sections too", prompt_text("fix-copilot.md"))

    def test_a_parked_proof_can_be_passed_by_hand(self):
        run = self.to_proof("Done.")
        run = self.finish_agent(run, run.step_agent, "implement", "Done.")
        run = self.finish_agent(run, run.step_agent, "implement", "Done.")
        self.assertEqual((run.status, run.current["id"]), ("parked", "proof"))
        self.assertEqual(self.engine.accept(run).current["id"], "ai-review")


if __name__ == "__main__":
    unittest.main()
