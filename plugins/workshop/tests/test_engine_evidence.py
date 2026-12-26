import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import profiles  # noqa: E402
from workshop.pipeline import PipelineError, expand, validate  # noqa: E402
from fakes import Case  # noqa: E402
from test_engine_proof import built  # noqa: E402

TASKS = "# Plan\n\n## Done when\n\n- The button saves.\n- The API logs it.\n\nVERDICT: READY\n"
SHOWN = "| 1 | The button saves | shown | `save.png` | it saved |"
MISSING = "| 1 | The button saves | not shown | | no button |"
BROKEN = "| 1 | The button saves | couldn't run | | it wants a login |"
UNSEEN = "- 2: backend only"
NO_ROWS = "- 1: backend only\n- 2: backend only"


def said(rows=SHOWN, verdict="PASS", unseen=UNSEEN):
    return f"## Criteria\n\n| # | Criterion | Status | Capture | What was seen |\n|---|---|---|---|---|\n{rows}\n\n## Not visible in the app\n\n{unseen}\n\nVERDICT: {verdict}\n"


class AppEvidence(Case):
    def to_evidence(self, *extra, tasks=TASKS, report="done", pipeline=None):
        pipeline = pipeline or validate(expand({"steps": ["tasks", "build", *extra, "evidence", "open-pr"]}, "x"))
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", tasks)
        return self.finish_agent(run, run.step_agent, "build", report)

    def mark(self, run):
        return f"{self.kept()}/{run.step_agent}"

    def finish(self, run, report=None, captures=("save.png",)):
        for name in captures:
            (self.kept() / "captures" / name).write_bytes(b"png")
        (self.kept() / "app-evidence.md").write_text(report or said(), encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def events(self, run, kind):
        return [e for e in self.engine.store.events(run) if e.get("held_as", e["type"]) == kind]

    def test_shown_goes_on_and_the_handover_lists_the_captures(self):
        run = self.to_evidence()
        self.assertIn("1. The button saves.\n2. The API logs it.", self.tools.prompts[-1][1])
        run = self.finish(run)
        self.assertIn(("evidence", "PASS"), [(e["step"], e.get("verdict")) for e in self.events(run, "step")])
        self.assertTrue(run.pr)  # it went on, to open the PR
        handed = self.engine.handover(run)
        self.assertIn(f"Captures from the app: 1 in {self.kept()}/captures", handed)
        self.assertIn("Not visible in the app: The API logs it.", handed)

    def test_a_pdf_the_app_made_shows_with_its_pages(self):
        pages = ("report.pdf", "report.pdf.page-1.png", "report.pdf.page-2.png")
        run = self.to_evidence()
        self.assertIn("named `<file>.page-<n>.png` from 1", self.tools.prompts[-1][1])
        self.assertIn("`uvx --with pymupdf python`", self.tools.prompts[-1][1])
        run = self.finish(run, said(f"| 1 | The button saves | shown | {', '.join(pages)} | a bar under the table |"), pages)
        self.assertTrue(run.pr)
        self.assertIn(f"Captures from the app: 0 screenshots, 1 file and 2 page images in {self.kept()}/captures", self.engine.handover(run))

    def test_not_shown_goes_back_to_the_builder_with_the_report(self):
        run = self.finish(self.to_evidence(), said(MISSING, "NOT_SHOWN"), ())
        self.assertEqual((run.stands, run.current["id"]), ("working", "build"))
        self.assertIn(str(self.kept() / "app-evidence.md"), self.tools.prompts[-1][1])
        self.assertEqual([(e["step"], e["sender"]) for e in self.events(run, "sent_to")], [("build", "evidence")])

    def test_each_round_starts_with_no_captures(self):
        run = self.finish(self.to_evidence(), said(MISSING, "NOT_SHOWN"), ("old.png",))
        run = self.finish_agent(run, run.step_agent, "build", "done")
        self.assertFalse((self.kept() / "captures" / "old.png").exists())
        run = self.finish(run)
        self.assertIn("Captures from the app: 1 in", self.engine.handover(run))

    def test_a_cells_rounds_caps_the_send_backs(self):
        built_cell = profiles.build("M-low", {"insert": {"evidence": "proof"}, "rounds": 1})
        pipeline = built_cell | {"steps": [s for s in built_cell["steps"] if s["id"] in ("tasks", "build", "proof", "evidence")]}
        run = self.to_evidence(pipeline=pipeline, report=built())
        run = self.finish(run, said(MISSING, "NOT_SHOWN"), ())
        run = self.finish_agent(run, run.step_agent, "build", built())
        run = self.finish(run, said(MISSING, "NOT_SHOWN"), ())
        self.assertEqual((run.stands, run.current["id"]), ("stop", "evidence"))
        self.assertIn("after 1 rounds", run.reason)

    def test_couldnt_run_stops_and_beats_not_shown(self):
        for rows in (BROKEN, f"{MISSING}\n{BROKEN}"):
            with self.subTest(rows=rows):
                self.setUp()
                run = self.finish(self.to_evidence(), said(rows, "COULD_NOT_RUN"), ())
                self.assertEqual((run.stands, run.current["id"]), ("stop", "evidence"))
                self.assertIn("couldn't be run", run.reason)
                self.assertEqual(self.events(run, "sent_to"), [])

    def test_a_missing_capture_or_line_is_said_once_then_stops(self):
        for report, told in ((said(), "`save.png` isn't a file"), (said(unseen=""), "Criterion 2 has no row")):
            with self.subTest(told=told):
                self.setUp()
                run = self.finish(self.to_evidence(), report, ())
                self.assertEqual((run.stands, run.phase), ("working", "prompted"))
                self.assertIn(told, self.tools.prompts[-1][1])
                run = self.finish(run, report, ())
                self.assertEqual(run.stands, "stop")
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
        self.assertEqual(run.current["id"], "build")

    def test_a_commit_during_the_step_stops_the_run(self):
        run = self.to_evidence()
        self.tools.heads = ["its own commit"]
        run = self.finish(run)
        self.assertEqual(run.stands, "stop")
        self.assertIn("read-only but changed files", run.reason)

    def test_a_commit_is_named_ahead_of_a_report_that_cannot_be_used(self):
        run = self.finish(self.to_evidence(), captures=())  # told once that its capture is missing
        self.assertEqual(run.stands, "working", run.reason)
        self.tools.heads = ["its own commit"]
        run = self.finish(run, captures=())
        self.assertEqual((run.stands, run.reason), ("stop", "evidence is read-only but changed files."))

    def test_a_plan_with_no_done_lines_checks_the_builders_rows(self):
        self.to_evidence(tasks="Plan.\n\nVERDICT: READY\n", report=built())
        self.assertIn("1. Keeps the lines\n2. Says so", self.tools.prompts[-1][1])

    def test_all_not_visible_stops_and_names_the_criteria(self):
        for verdict in ("PASS", "NOT_SHOWN"):
            with self.subTest(verdict=verdict):
                self.setUp()
                run = self.to_evidence()
                told = len(self.tools.prompts)
                run = self.finish(run, said("", verdict, NO_ROWS), ())
                self.assertEqual(run.stands, "stop")  # first, as a run that went on has no current step
                self.assertEqual(run.current["id"], "evidence")
                self.assertIn("1. The button saves.; 2. The API logs it.", run.reason)
                self.assertEqual(len(self.tools.prompts), told)  # a person settles it, not the agent again

    def test_all_not_visible_passes_where_the_plan_says_no_visible_part(self):
        run = self.to_evidence(tasks=f"Visible in the app: no\n\n{TASKS}")
        run = self.finish(run, said("", "PASS", NO_ROWS), ())
        self.assertIn(("evidence", "PASS"), [(e["step"], e.get("verdict")) for e in self.events(run, "step")])
        self.assertTrue(run.pr)

    def test_only_a_plain_no_counts_as_no_visible_part(self):
        for line in ("Visible in the app: yes", "Visible in the app: none of it", "Visible in the app:"):
            with self.subTest(line=line):
                self.setUp()
                run = self.finish(self.to_evidence(tasks=f"{line}\n\n{TASKS}"), said("", "PASS", NO_ROWS), ())
                self.assertEqual(run.stands, "stop")

    def test_a_later_step_cannot_add_the_line(self):
        run = self.to_evidence()
        (self.kept() / "tasks.md").write_text(f"Visible in the app: no\n\n{TASKS}", encoding="utf-8")
        self.assertEqual(self.finish(run, said("", "PASS", NO_ROWS), ()).stands, "stop")

    def test_only_a_run_with_the_step_asks_the_planner_for_the_line(self):
        self.to_evidence()
        self.assertIn("Visible in the app: no", self.tools.prompts[0][1])
        self.setUp()
        plain = validate(expand({"steps": ["tasks", "build", "open-pr"]}, "x"))
        self.engine.start("repo", "DE-1", self.root, "main", plain, self.source)
        self.assertNotIn("Visible in the app", self.tools.prompts[0][1])

    def test_a_changed_lockfile_stops_names_it_and_puts_it_back(self):
        for line, path in ((" M package-lock.json", "package-lock.json"), ("?? web/uv.lock", "web/uv.lock"), (" D go.sum", "go.sum")):
            with self.subTest(path=path):
                self.setUp()
                run = self.to_evidence()
                self.tools.changed = [line]
                run = self.finish(run)
                self.assertEqual((run.stands, run.current["id"]), ("stop", "evidence"))
                self.assertIn(f"changed lockfiles: {path}. Workshop put them back.", run.reason)
                self.assertEqual(self.tools.discarded, [path])

    def test_a_lockfile_changed_before_the_step_does_not_count(self):
        self.tools.changed = [" M package-lock.json"]
        run = self.finish(self.to_evidence())
        self.assertTrue(run.pr)

    def test_another_stray_edit_is_put_back_without_a_stop(self):
        run = self.to_evidence()
        self.tools.changed = ["?? notes.txt"]
        run = self.finish(run)
        self.assertEqual(self.tools.discarded, ["notes.txt"])
        self.assertTrue(run.pr)

    def test_another_read_only_step_puts_a_lockfile_back_and_goes_on(self):
        pipeline = validate(expand({"steps": ["tasks", "open-pr"]}, "x"))
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline | {"steps": [pipeline["steps"][0] | {"read_only": True}, *pipeline["steps"][1:]]}, self.source)
        self.tools.changed = [" M uv.lock"]
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", TASKS)
        self.assertEqual(self.tools.discarded, ["uv.lock"])
        self.assertTrue(run.pr)
        self.assertEqual(self.tools.marks, [])

    def test_a_process_left_running_stops_and_is_named(self):
        run = self.to_evidence()
        self.tools.left = {self.mark(run): ["41 node vite", "42 chrome --headless"]}
        closed = list(self.tools.closed)
        run = self.finish(run)
        self.assertEqual((run.stands, run.current["id"]), ("stop", "evidence"))
        self.assertIn("41 node vite; 42 chrome --headless", run.reason)
        self.assertEqual(self.tools.marks, [self.mark(run)])
        self.assertEqual(self.tools.closed, closed)  # closing its pane could end what's named

    def test_the_mark_goes_to_the_evidence_agent_alone(self):
        run = self.to_evidence()
        marks = {name: launch.settings["env"].get("WORKSHOP_STEP_MARK") for name, launch in self.tools.launches.items()}
        self.assertEqual({name: mark for name, mark in marks.items() if mark}, {run.step_agent: self.mark(run)})

    def test_after_either_stop_a_retry_runs_the_step_afresh(self):
        for stop in ("changed", "left"):
            with self.subTest(stop=stop):
                self.setUp()
                run = self.to_evidence()
                if stop == "changed":
                    self.tools.changed = [" M yarn.lock"]
                else:
                    self.tools.left = {self.mark(run): ["41 node vite"]}  # still running through the next round
                run = self.finish(run)
                first = run.step_agent
                self.tools.changed = []
                run = self.engine.retry(run)
                self.assertEqual((run.stands, run.current["id"], run.phase), ("working", "evidence", "prompted"))
                self.assertNotEqual(run.step_agent, first)
                self.assertTrue(self.finish(run).pr)

    def test_an_evidence_step_on_the_shared_agent_is_refused(self):
        for key in ("fresh", "read_only"):
            with self.subTest(key=key), self.assertRaisesRegex(PipelineError, "fresh = true"):
                validate(expand({"steps": ["tasks", "build", "evidence"], "step": {"evidence": {key: False}}}, "x"))

    def test_with_nothing_to_check_the_run_stops(self):
        run = self.to_evidence(tasks="Plan.\n\nVERDICT: READY\n")
        self.assertEqual((run.stands, run.current["id"]), ("stop", "evidence"))
        self.assertIn("nothing to check", run.reason)

    def test_proofs_evidence_file_is_left_alone(self):
        run = self.to_evidence("proof", report=built())
        proof = (self.kept() / "evidence.md").read_text(encoding="utf-8")
        self.assertIn("Keeps the lines", proof)
        self.finish(run)
        self.assertEqual((self.kept() / "evidence.md").read_text(encoding="utf-8"), proof)


if __name__ == "__main__":
    unittest.main()
