"""Stops and questions are posted on the work item, which the builder reads, so those comments name no hidden test."""

import isolation  # noqa: F401
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_engine_proof_hidden import CODE, ENTRIES, STEPS, TASKS, Hidden  # noqa: E402
from workshop.pipeline import expand, validate  # noqa: E402

SECRETS = ("tests/test_", "test_lock", "test_stays", "test_locks", "hidden-tests/tree")


class Withheld:
    def assert_off_the_work_item(self):
        posted = "\n".join(self.source.reports)
        for secret in SECRETS:
            self.assertNotIn(secret, posted)
        self.assertIn("`hidden-tests/stop-reason.md`", self.source.reports[-1])

    def assert_withheld(self, run, *full):
        self.assertEqual(run.stands, "stop")
        self.assert_off_the_work_item()
        kept = (self.kept() / "hidden-tests" / "stop-reason.md").read_text(encoding="utf-8")
        for part in full:
            self.assertIn(part, kept)


class Writer(Withheld, Hidden):
    def writing(self, entries):
        run = self.engine.start("repo", "DE-1", self.root, "main", validate(expand({"steps": STEPS}, "x")), self.source)
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", TASKS)
        self.write_tests(entries)
        return run

    def stopped(self, entries, report="VERDICT: READY\n"):
        run = self.writing(entries)
        for _ in range(2):  # told once, then stopped
            run = self.finish_agent(run, run.step_agent, "acceptance-tests", report)
        return run

    def test_a_quoted_file_is_not_named_on_the_work_item(self):
        run = self.stopped(ENTRIES, f"{CODE}\n\nVERDICT: READY\n")
        self.assert_withheld(run, "The report holds a line of `tree/tests/test_lock.py`.")

    def test_a_missing_file_is_not_named_on_the_work_item(self):
        run = self.stopped([ENTRIES[0] | {"files": ["tests/test_gone.py"]}, *ENTRIES[1:]])
        self.assert_withheld(run, '"tests/test_gone.py" isn\'t a file under')

    def test_a_bad_entry_is_not_printed_on_the_work_item(self):
        run = self.stopped([{"line": 9, "files": ["tests/test_lock.py"], "test": "tests/test_lock.py::test_locks"}, *ENTRIES])
        self.assert_withheld(run, "tests/test_lock.py::test_locks")

    def test_a_question_does_not_name_a_hidden_test_on_the_work_item(self):
        run = self.writing(ENTRIES)
        asked = "Ask: Keep tests/test_lock.py::test_locks?"
        (self.engine.store.files(run) / "ask.md").write_text(f"{asked}\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait")
        self.assertIn(asked, run.reason)
        self.assert_off_the_work_item()
        self.assertIn("Keep tests/test_lock.py::test_locks?", self.file("hidden-tests/stop-reason.md"))


class Copied(Withheld, Hidden):
    """A retry and an answer copy the reason to `answers.md` and on to the builder, which reads both."""

    def assert_not_copied(self):
        for read in (self.file("answers.md"), self.tools.prompts[-1][1]):
            for secret in SECRETS:
                self.assertNotIn(secret, read)
        self.assertIn("`hidden-tests/stop-reason.md`", self.file("answers.md"))

    def test_a_retry_copies_no_hidden_test(self):
        run = self.to_build()
        self.tools.secrets = ["tests/test_lock.py:2"]
        run = self.build(run)
        self.assertIn("tests/test_lock.py:2", run.reason)
        self.tools.secrets, sent = [], len(self.tools.prompts)
        self.engine.retry(run, "Taken out.")
        self.assertGreater(len(self.tools.prompts), sent)
        self.assert_not_copied()

    def test_an_answer_copies_no_hidden_test(self):
        run = self.to_build()
        (self.engine.store.files(run) / "ask.md").write_text("Ask: Keep tests/test_lock.py::test_locks?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(run.stands, "wait")
        sent = len(self.tools.prompts)
        self.engine.answer(run, "Yes.")
        self.assertGreater(len(self.tools.prompts), sent)
        self.assert_not_copied()


class Proof(Withheld, Hidden):
    def test_committed_files_that_differ_are_not_named_on_the_work_item(self):
        run = self.to_build()
        self.copy().parent.mkdir(parents=True)
        self.copy().write_text("theirs", encoding="utf-8")
        self.tools.held = {"tests/test_lock.py": "theirs"}
        self.assert_withheld(self.build(run), "committed files differ from them: tests/test_lock.py.")

    def test_files_in_the_way_are_not_named_on_the_work_item(self):
        run = self.to_build()
        self.copy().parent.mkdir(parents=True)
        self.copy().write_text("theirs", encoding="utf-8")
        self.assert_withheld(self.build(run), "proof didn't put there: tests/test_lock.py.")

    def test_a_second_stop_adds_to_the_full_reason(self):
        run = self.to_build()
        self.copy().parent.mkdir(parents=True)
        self.copy().write_text("theirs", encoding="utf-8")
        run = self.build(run)
        self.copy().unlink()
        self.copy("test_stays.py").write_text("theirs", encoding="utf-8")
        self.assert_withheld(self.engine.retry(run), "put there: tests/test_lock.py.", "put there: tests/test_stays.py.")

    def test_edited_copies_are_not_named_on_the_work_item(self):
        run = self.to_proof()
        self.copy().write_text("edited", encoding="utf-8")
        run.phase = ""
        self.engine.save(run)
        self.assert_withheld(self.engine.advance(run), "edited since proof laid its copies: tests/test_lock.py.")

    def test_a_changed_copy_is_not_named_on_the_work_item(self):
        run = self.to_proof()
        with mock.patch.object(self.tools, "proof_snapshot", return_value="other"), mock.patch.object(self.tools, "touched", return_value=["tests/test_lock.py"]):
            run = self.ran(run, "hidden-0", 0)
        self.assert_withheld(run, "changed files, which would land in the PR: tests/test_lock.py.")

    def test_a_failed_copy_does_not_name_its_path_on_the_work_item(self):
        run = self.to_build()
        with mock.patch.object(shutil, "copyfile", side_effect=OSError("no room: 'hidden-tests/tree/tests/test_lock.py'")):
            run = self.build(run)
        self.assert_withheld(run, "no room")


if __name__ == "__main__":
    unittest.main()
