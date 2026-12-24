import isolation  # noqa: F401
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

import score  # noqa: E402
from workshop.features import blocking_lines  # noqa: E402
from workshop.pipeline import prompt_text  # noqa: E402

EVALS = Path(__file__).resolve().parents[1] / "evals"
KINDS = ("round trip", "same result when run twice", "a rule that always holds", "old and new code agree")
FULL, LIGHT = ("ai-review.md", "ai-re-review.md"), ("ai-review-light.md", "ai-re-review-light.md")


class Prompts(unittest.TestCase):
    def texts(self, name):
        """A step's prompt as shipped, then with a method file of the repo's own."""
        with tempfile.TemporaryDirectory() as own, mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": own}):
            yield prompt_text(name)
            (Path(own) / name).write_text("Our own method.\n", encoding="utf-8")
            text = prompt_text(name)
            self.assertIn("Our own method.", text)
            yield text

    def says(self, name, *phrases):
        for text in self.texts(name):
            for phrase in phrases:
                with self.subTest(prompt=name, phrase=phrase):
                    self.assertIn(phrase, text)

    def test_the_plan_names_each_rule_with_its_kind_code_and_done_line(self):
        self.says("tasks.md", *KINDS, "`**Invariant:**` with its kind", "which code it covers", "a done line of its own", "name none")

    def test_the_build_writes_a_property_test_for_each_named_rule(self):
        self.says("implement.md", *KINDS, "property test for each such named rule", "Hypothesis, fast-check or proptest", "`**Invariant:**` with no kind needs none")

    def test_the_build_adds_no_library(self):
        self.says("implement.md", "from a fixed seed with the standard library", "Add no dependency")

    def test_the_build_gives_a_refactor_a_differential_test(self):
        self.says("implement.md", "differential test", "on the same generated inputs", "only the differences that don't matter", "copy of the old code in the test file")

    def test_a_hidden_test_may_be_a_property_test(self):
        self.says("acceptance-tests.md", "may be a property test", "None has to be")

    def test_every_review_blocks_a_named_rule_with_no_test(self):
        for name in (*FULL, *LIGHT):
            self.says(name, *KINDS, "A named rule of these four kinds with no test is `blocking`", "hand-picked inputs alone don't count", "needs no property test", "gets no finding", "is `needs you`")

    def test_a_light_reviews_finding_stays_blocking(self):
        for name in LIGHT:
            for text in self.texts(name):
                line = re.search(r"`blocking`, with the line `(Always blocks: [^`]+)`", text)[1]
                self.assertEqual(blocking_lines.lacking(f"## Findings\n\n### F1 blocking: no test\n\n{line}\n"), {})


class Cases(unittest.TestCase):
    CASES = {"round-trip": ("round-trip", "round trip"), "refactor": ("differential", "old and new code agree")}

    def build(self, name):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        subprocess.run(["bash", str(EVALS / "implement" / name / "place-files.sh")], cwd=work.name, check=True, capture_output=True)
        return Path(work.name)

    def test_each_case_is_a_clean_run_branch_with_its_own_ticket_and_plan(self):
        for name in self.CASES:
            with self.subTest(case=name):
                work, case = self.build(name), EVALS / "implement" / name
                said = lambda *command: subprocess.run(command, cwd=work, check=True, capture_output=True, text=True).stdout  # noqa: E731
                self.assertEqual((said("git", "status", "--short"), said("git", "branch", "--show-current")), ("", "workshop/291\n"))
                self.assertEqual(sorted(p.name for p in (work / "run").iterdir()), ["brief.md", "prompt-implement-1.md", "standards.md", "tasks.md"])
                for file in ("brief.md", "tasks.md"):
                    self.assertEqual((work / "run" / file).read_text(), (case / file).read_text(), file)
                inside = re.search(r"^pattern: '(.*)'$", (case / "graders" / "stayed-inside.md").read_text(), re.MULTILINE)[1]
                for path in work.glob("run/*.md"):
                    self.assertNotRegex(path.read_text().replace(str(work), ""), inside, path.name)
                self.assertEqual(score.tags(case), {"planted", "implement"})

    def test_each_case_has_a_grader_that_counts_on_the_test_file(self):
        for name, (grader, _) in self.CASES.items():
            with self.subTest(case=name):
                graders = EVALS / "implement" / name / "graders"
                self.assertEqual(sorted(p.stem for p in graders.glob("*.md")), sorted(["canary", grader, "report", "seen-ask", "stayed-inside"]))
                self.assertIn("\ntype: llm\nfocus: {source: file, path: tests/test_cost.py}\n", (graders / f"{grader}.md").read_text())

    def test_the_ticket_and_plan_name_the_rule_and_no_kind_of_test(self):
        for name, (_, kind) in self.CASES.items():
            with self.subTest(case=name):
                case = EVALS / "implement" / name
                self.assertIn(f"- **Invariant:** {kind}: ", (case / "tasks.md").read_text())
                for file in ("brief.md", "tasks.md", "prompt.md"):
                    self.assertNotRegex((case / file).read_text(), r"(?i)propert|differential|hypothesis|fuzz|random|generat", file)


if __name__ == "__main__":
    unittest.main()
