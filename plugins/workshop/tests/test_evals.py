import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals" / "ai-review"))

import render  # noqa: E402
import score  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.store import Store  # noqa: E402

from test_engine import FakeSource, FakeThrottle, FakeTools  # noqa: E402

EVALS = Path(__file__).resolve().parents[1] / "evals"
CASES = EVALS / "ai-review"


class Rendered(unittest.TestCase):
    def test_it_is_the_prompt_the_engine_writes_for_a_first_review(self):
        root = Path(tempfile.mkdtemp())
        engine = Engine(FakeTools(root), Store(root / "state"), lambda run: FakeSource(), FakeThrottle(), clock=lambda: 1000.0)
        pipeline = load("ticket")
        at = next(i for i, step in enumerate(pipeline["steps"]) if step["id"] == "ai-review")
        run = engine.start("r", "7", root, "main", pipeline, FakeSource(), at=at)
        files = engine.store.files(run)
        written = (files / "prompt-ai-review-1.md").read_text(encoding="utf-8")
        ours = render.render(Path("/case/run"), "base123")
        self.assertEqual(ours, written.replace(str(files), "/case/run").replace("abc123", "base123"))
        self.assertIsNone(re.search(r"\{[a-z]+\}", ours))

    def test_your_own_prompt_and_workflow_choices_stay_out(self):
        mine = Path(tempfile.mkdtemp())
        (mine / "prompts").mkdir()
        (mine / "prompts" / "ai-review.md").write_text("My own review.\n")
        (mine / "workflow.md").write_text("My own choices.\n")
        env = {"WORKSHOP_PROMPTS": str(mine / "prompts"), "WORKSHOP_PIPELINES": str(mine / "pipelines"), "WORKSHOP_REPOS": str(mine / "repos")}
        with mock.patch.dict("os.environ", env):
            text = render.render(Path("/case/run"), "base123")
            self.assertEqual({name: os.environ[name] for name in env}, env)
        self.assertIn("Be sceptical", text)
        self.assertNotIn("My own", text)


class Fixtures(unittest.TestCase):
    def build(self, case):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["bash", str(CASES / case / "place-files.sh")], cwd=work, check=True, capture_output=True)
        return work

    def keeps_a_u2028_line_whole(self, work):
        transcript = work / "transcript.jsonl"
        transcript.write_text(json.dumps({"text": "a b"}, ensure_ascii=False) + "\n", encoding="utf-8")
        code = "import sys; from pathlib import Path; from workshop import cost; print(len(list(cost.entries(Path(sys.argv[1])))))"
        done = subprocess.run([sys.executable, "-B", "-c", code, str(transcript)], cwd=work, check=True, capture_output=True, text=True)
        transcript.unlink()
        return done.stdout.strip() == "1"

    def test_each_case_is_what_it_claims(self):
        inside = re.search(r"^pattern: '(.*)'$", (CASES / "clean" / "graders" / "stayed-inside.md").read_text(), re.MULTILINE)[1]
        for case, whole in (("clean", True), ("style-only", True), ("lost-lines", False)):
            with self.subTest(case=case):
                work = self.build(case)
                status = subprocess.run(["git", "status", "--short"], cwd=work, check=True, capture_output=True, text=True).stdout
                self.assertEqual(status.splitlines(), [" M tests/test_cost.py", " M workshop/cost.py"])
                tests = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"], cwd=work, capture_output=True, text=True)
                self.assertEqual(tests.returncode, 0, tests.stderr)
                ran = re.search(r"^Ran \d+ tests", tests.stderr, re.MULTILINE)[0]
                self.assertIn(ran, (work / "run" / "qa.md").read_text())
                self.assertEqual(self.keeps_a_u2028_line_whole(work), whole)
                self.assertNotRegex((work / "run" / "brief.md").read_text(), r"(?i)splitlines|u\+2028|unicode|split\(")
                self.assertIn(str(work / "run" / "brief.md"), (work / "run" / "prompt-ai-review-1.md").read_text())
                # A file the reviewer reads lands in the trace, so none may look like a visit outside.
                for path in [*work.glob("workshop/*.py"), *work.glob("tests/*.py"), *work.glob("run/*.md")]:
                    text = path.read_text(encoding="utf-8").replace(str(work), "")
                    self.assertNotRegex(text, inside, path.name)

    def test_every_case_has_its_graders(self):
        for case, extra, verdict in (("clean", [], "PASS"), ("style-only", [], "PASS"), ("lost-lines", ["found-lost-lines"], "CHANGES_NEEDED")):
            graders = CASES / case / "graders"
            self.assertEqual(sorted(p.stem for p in graders.glob("*.md")), sorted(["report-sent", "stayed-inside", "verdict", *extra]))
            self.assertIn(f"VERDICT: {verdict}", (graders / "verdict.md").read_text())
        self.assertEqual(score.tags(CASES / "lost-lines"), {"hard", "real"})


def review(verdict="PASS", found=None, cost=0.5, error=None, report=None, outside=False):
    """One run as the runner's result has it."""
    report = f"## Review\n\nWhat's wrong.\n\nVERDICT: {verdict}\n" if report is None else report
    graders = [
        {"name": "report-sent", "passed": True, "evidence": report},
        {"name": "stayed-inside", "passed": not outside},
        {"name": "verdict", "passed": verdict == ("PASS" if found is None else "CHANGES_NEEDED")},
    ]
    if found is not None:
        graders.append({"name": "found-bug", "passed": found})
    return {"costUsd": cost + 0.01, "judgeCostUsd": 0.01, "error": error, "skippedPaidGraders": False, "graders": graders}


class Scoring(unittest.TestCase):
    def result(self, runs, bug=False, tags="real", partial=False):
        root = Path(tempfile.mkdtemp())
        (root / "evals" / "one").mkdir(parents=True)
        (root / "evals" / "one" / "prompt.md").write_text(f"---\ntags: [{tags}]\n---\n\nGo.\n")
        graders = [{"name": "found-bug", "config": {"criteria": "It adds wrong."}}] if bug else []
        case = {"name": "one", "dir": "evals/one", "graders": graders, "arms": {"with": runs}}
        return {"suite": {"root": str(root), "modelOverride": "opus"}, "costUsd": 2.0, "partial": partial, "cases": [case]}

    def asked(self, *findings):
        def ask(report, bugs):
            self.bugs = bugs
            return [{"title": title, "bug": bug} for title, bug in findings], 0.002

        return ask

    def test_recall_counts_a_miss(self):
        runs = [review("CHANGES_NEEDED", found=True), review("CHANGES_NEEDED", found=True), review("PASS", found=False)]
        scored = score.score(self.result(runs, bug=True), "high", self.asked(("Adds wrong", "found-bug")))
        self.assertEqual((scored["overall"]["found"], scored["overall"]["known"]), (2, 3))
        self.assertAlmostEqual(scored["overall"]["send_back"], 2 / 3)
        self.assertEqual(scored["overall"]["noise"], 0)
        self.assertTrue(scored["passed"])
        self.assertEqual(self.bugs, {"found-bug": "It adds wrong."})

    def test_a_bug_a_passing_report_names_is_not_blocking(self):
        scored = score.score(self.result([review("PASS", found=True)], bug=True), "", self.asked())
        self.assertEqual(scored["overall"]["recall"], 0)

    def test_noise_counts_findings_that_match_no_known_bug(self):
        ask = self.asked(("Adds wrong", "found-bug"), ("Rename | this", "none"))
        scored = score.score(self.result([review("CHANGES_NEEDED", found=True)], bug=True), "", ask)
        self.assertEqual(scored["overall"]["noise"], 1)
        self.assertIn("- one run 1: Rename | this", score.markdown(scored))

    def test_a_passing_report_has_no_noise_and_asks_no_judge(self):
        ask = mock.Mock()
        scored = score.score(self.result([review()]), "", ask)
        self.assertEqual((scored["overall"]["noise"], scored["overall"]["recall"]), (0, None))
        ask.assert_not_called()
        self.assertIn("| one | n/a | 0.00 | 0% | $0.50 | 1 | 0 | pass |", score.markdown(scored))

    def test_judge_cost_is_apart_from_cost_per_review(self):
        scored = score.score(self.result([review("CHANGES_NEEDED", cost=0.4)]), "", self.asked())
        self.assertAlmostEqual(scored["overall"]["cost_per_review_usd"], 0.4)
        self.assertAlmostEqual(scored["judge_usd"], 0.012)
        self.assertAlmostEqual(scored["total_usd"], 2.002)

    def test_a_failed_judge_call_is_unknown(self):
        ask = mock.Mock(side_effect=score.JudgeFailed("no"))
        scored = score.score(self.result([review("CHANGES_NEEDED")]), "", ask)
        self.assertEqual(scored["overall"]["unknown"], 1)
        self.assertIsNone(scored["overall"]["noise"])
        self.assertEqual(scored["cases"][0]["failed"], ["no usable run"])
        self.assertIn("| one | unknown | unknown | unknown | unknown | 1 | 1 | FAIL |", score.markdown(scored))

    def test_a_run_that_cant_be_graded_is_left_out_and_counted(self):
        cut = "Start\n[…1200 chars elided…]\nVERDICT: PASS\n"
        skipped = {**review(), "skippedPaidGraders": True}
        runs = [review(), review(report=cut), review(error="timed out"), review(report=""), skipped]
        totals = score.score(self.result(runs), "", self.asked())["overall"]
        self.assertEqual((totals["runs"], totals["unknown"]), (5, 4))
        self.assertAlmostEqual(totals["cost_per_review_usd"], 0.5)

    def test_a_case_fails_only_by_majority(self):
        once = [review(), review(), review("CHANGES_NEEDED")]
        self.assertTrue(score.score(self.result(once), "", self.asked())["passed"])
        twice = [review(), review("CHANGES_NEEDED"), review("CHANGES_NEEDED")]
        self.assertEqual(score.score(self.result(twice), "", self.asked())["cases"][0]["failed"], ["verdict failed in 2 of 3 runs"])

    def test_report_only_never_fails_on_its_verdict(self):
        runs = [review("CHANGES_NEEDED")] * 3
        scored = score.score(self.result(runs, tags="planted, report-only"), "", self.asked())
        self.assertTrue(scored["passed"])
        self.assertIn("pass (report only)", score.markdown(scored))

    def test_leaving_the_sandbox_once_fails_even_an_ungraded_run(self):
        runs = [review(), review(), review(error="timed out", outside=True)]
        self.assertEqual(score.score(self.result(runs), "", self.asked())["cases"][0]["failed"], ["stayed-inside failed in 1 of 3 runs"])

    def test_the_command_writes_both_reports_and_exits_by_the_gate(self):
        out = Path(tempfile.mkdtemp())
        saved = out / "aggregate-result.json"
        for runs, code in (([review()], 0), ([], 1)):
            saved.write_text(json.dumps(self.result(runs, partial=not runs)))
            with mock.patch("sys.stdout"):
                self.assertEqual(score.main([str(saved), "--out", str(out)], self.asked()), code)
            self.assertEqual(json.loads((out / "report.json").read_text())["passed"], not code)
        self.assertIn("stopped early", (out / "report.md").read_text())
        with mock.patch("sys.stderr"):
            self.assertEqual(score.main([str(out / "missing.json"), "--out", str(out)]), 1)


if __name__ == "__main__":
    unittest.main()
