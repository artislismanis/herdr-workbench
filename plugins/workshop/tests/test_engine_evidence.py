import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import profiles  # noqa: E402
from workshop.pipeline import expand, validate  # noqa: E402
from fakes import Case  # noqa: E402
from test_engine_proof import built  # noqa: E402

TASKS = "# Plan\n\n## Done when\n\n- The button saves.\n- The API logs it.\n\nVERDICT: READY\n"
SHOWN = "| 1 | The button saves | shown | `save.png` | it saved |"
MISSING = "| 1 | The button saves | not shown | | no button |"
BROKEN = "| 1 | The button saves | couldn't run | | it wants a login |"
UNSEEN = "- 2: backend only"


def said(rows=SHOWN, verdict="PASS", unseen=UNSEEN):
    return f"## Criteria\n\n| # | Criterion | Status | Capture | What was seen |\n|---|---|---|---|---|\n{rows}\n\n## Not visible in the app\n\n{unseen}\n\nVERDICT: {verdict}\n"


class AppEvidence(Case):
    def to_evidence(self, *extra, tasks=TASKS, report="done", pipeline=None):
        pipeline = pipeline or validate(expand({"steps": ["tasks", "implement", *extra, "evidence", "open-pr"]}, "x"))
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-de-1", "tasks", tasks)
        return self.finish_agent(run, run.step_agent, "implement", report)

    def finish(self, run, report=None, captures=("save.png",)):
        for name in captures:
            (self.kept() / "captures" / name).write_bytes(b"png")
        (self.kept() / "app-evidence.md").write_text(report or said(), encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def events(self, run, kind):
        return [e for e in self.engine.store.events(run) if e["type"] == kind]

    def test_shown_goes_on_and_the_handover_lists_the_captures(self):
        run = self.to_evidence()
        self.assertIn("1. The button saves.\n2. The API logs it.", self.tools.prompts[-1][1])
        run = self.finish(run)
        self.assertIn(("evidence", "PASS"), [(e["step"], e.get("verdict")) for e in self.events(run, "step")])
        self.assertTrue(run.pr)  # it went on, to open the PR
        handed = self.engine.handover(run)
        self.assertIn(f"Captures from the app: 1 in {self.kept()}/captures", handed)
        self.assertIn("Not visible in the app: The API logs it.", handed)

    def test_not_shown_goes_back_to_the_builder_with_the_report(self):
        run = self.finish(self.to_evidence(), said(MISSING, "NOT_SHOWN"), ())
        self.assertEqual((run.status, run.current["id"]), ("running", "implement"))
        self.assertIn(str(self.kept() / "app-evidence.md"), self.tools.prompts[-1][1])
        self.assertEqual([(e["step"], e["by"]) for e in self.events(run, "sent_back")], [("implement", "evidence")])

    def test_each_round_starts_with_no_captures(self):
        run = self.finish(self.to_evidence(), said(MISSING, "NOT_SHOWN"), ("old.png",))
        run = self.finish_agent(run, run.step_agent, "implement", "done")
        self.assertFalse((self.kept() / "captures" / "old.png").exists())
        run = self.finish(run)
        self.assertIn("Captures from the app: 1 in", self.engine.handover(run))

    def test_a_cells_rounds_caps_the_send_backs(self):
        built_cell = profiles.build("M-low", {"insert": {"evidence": "proof"}, "rounds": 1})
        pipeline = built_cell | {"steps": [s for s in built_cell["steps"] if s["id"] in ("tasks", "implement", "proof", "evidence")]}
        run = self.to_evidence(pipeline=pipeline, report=built())
        run = self.finish(run, said(MISSING, "NOT_SHOWN"), ())
        run = self.finish_agent(run, run.step_agent, "implement", built())
        run = self.finish(run, said(MISSING, "NOT_SHOWN"), ())
        self.assertEqual((run.status, run.current["id"]), ("parked", "evidence"))
        self.assertIn("after 1 rounds", run.reason)

    def test_couldnt_run_stops_and_beats_not_shown(self):
        for rows in (BROKEN, f"{MISSING}\n{BROKEN}"):
            with self.subTest(rows=rows):
                self.setUp()
                run = self.finish(self.to_evidence(), said(rows, "COULD_NOT_RUN"), ())
                self.assertEqual((run.status, run.current["id"]), ("parked", "evidence"))
                self.assertIn("couldn't be run", run.reason)
                self.assertEqual(self.events(run, "sent_back"), [])

    def test_a_missing_capture_or_line_is_said_once_then_stops(self):
        for report, told in ((said(), "`save.png` isn't a file"), (said(unseen=""), "Criterion 2 has no row")):
            with self.subTest(told=told):
                self.setUp()
                run = self.finish(self.to_evidence(), report, ())
                self.assertEqual((run.status, run.phase), ("running", "prompted"))
                self.assertIn(told, self.tools.prompts[-1][1])
                run = self.finish(run, report, ())
                self.assertEqual(run.status, "parked")
                self.assertIn(told, run.reason)

    def test_a_verdict_that_disagrees_is_told_once_then_the_rows_decide(self):
        run = self.to_evidence()
        before = len(self.tools.prompts)
        run = self.finish(run, said(MISSING, "PASS"), ())
        sent = self.tools.prompts[before:]
        self.assertEqual(len(sent), 1)
        self.assertIn("call for `VERDICT: NOT_SHOWN`", sent[0][1])
        self.assertIn("Couldn't run beats not shown", sent[0][1])
        self.assertNotIn("### F1", sent[0][1])
        run = self.finish(run, said(MISSING, "PASS"), ())
        self.assertEqual(run.current["id"], "implement")

    def test_a_commit_during_the_step_stops_the_run(self):
        run = self.to_evidence()
        self.tools.heads = ["its own commit"]
        run = self.finish(run)
        self.assertEqual(run.status, "parked")
        self.assertIn("read-only but changed files", run.reason)

    def test_a_plan_with_no_done_lines_checks_the_builders_rows(self):
        self.to_evidence(tasks="Plan.\n\nVERDICT: READY\n", report=built())
        self.assertIn("1. Keeps the lines\n2. Says so", self.tools.prompts[-1][1])

    def test_with_nothing_to_check_the_run_stops(self):
        run = self.to_evidence(tasks="Plan.\n\nVERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"]), ("parked", "evidence"))
        self.assertIn("nothing to check", run.reason)

    def test_proofs_evidence_file_is_left_alone(self):
        run = self.to_evidence("proof", report=built())
        proof = (self.kept() / "evidence.md").read_text(encoding="utf-8")
        self.assertIn("Keeps the lines", proof)
        self.finish(run)
        self.assertEqual((self.kept() / "evidence.md").read_text(encoding="utf-8"), proof)


if __name__ == "__main__":
    unittest.main()
