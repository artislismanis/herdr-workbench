"""The request for a design note names every report its sender wrote."""
import isolation  # noqa: F401
import unittest

import test_engine_finding_tests as finding
import test_engine_keeping as keeping
from fakes import Case

OTHER = ["DIFFERENT | another theory"] * 20  # no diagnostic, so the request is in the prompt itself


class FindingTestReports(Case):
    writes_notes = True
    review, land, rework, ran = finding.FindingTests.review, finding.FindingTests.land, finding.FindingTests.rework, finding.FindingTests.ran

    def setUp(self):
        super().setUp()
        self.tools.read_file = lambda path: path.read_text() if path.is_file() else None

    def test_a_send_back_by_finding_tests_names_their_reports(self):
        self.tools.replies = list(OTHER)
        run = self.review()
        self.land()
        for theory in ("one", "two"):
            (self.kept() / "premise.md").write_text(f"PREMISE: {theory}\n")
            run = self.rework(run)
            while run.phase.startswith("proof-"):
                run = self.ran(run, 1)
        sent = self.tools.prompts[-1][1]
        for name in ("finding-tests.md", "finding-tests-1.md"):
            self.assertIn(str(self.kept() / name), sent)


class CiReports(Case):
    writes_notes = True
    RED, GREEN = keeping.WorkItemCi.RED, keeping.WorkItemCi.GREEN
    start, at_ci, later = keeping.WorkItemCi.start, keeping.WorkItemCi.at_ci, keeping.WorkItemCi.later

    def test_a_second_red_ci_names_both_reports(self):
        self.tools.replies = list(OTHER)
        run = self.at_ci()
        self.tools.ci = self.RED
        run = self.later(run)
        (self.kept() / "premise.md").write_text("PREMISE: one\n")
        run = self.finish_agent(run, run.step_agent or "ws-fd420d-de-1", "build", "done\n")
        run = self.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
        self.tools.ci = self.RED
        run = self.later(run)
        self.assertEqual(run.current["id"], "build")
        sent = self.tools.prompts[-1][1]
        for name in ("ci.md", "ci-1.md"):
            self.assertIn(str(self.kept() / name), sent)


if __name__ == "__main__":
    unittest.main()
