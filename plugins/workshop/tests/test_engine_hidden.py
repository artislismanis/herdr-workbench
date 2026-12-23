import isolation  # noqa: F401
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import hidden, profiles  # noqa: E402
from workshop.pipeline import blocks, expand, validate  # noqa: E402
from fakes import Case  # noqa: E402

TASKS = """# Plan

## Done when

- A locked account is refused (high confidence).
  It stays locked after a restart.
- The message reads well.

## Risks

- None.
"""
CODE = "    assert login('sam', 'wrong').refused_for_good"
GOOD = [{"line": 1, "files": ["tests/test_lock.py"], "test": "tests/test_lock.py::test_locks"}, {"line": 2, "reason": "Only a person can judge wording."}]


class Written(Case):
    def writing(self, pipeline=None):
        pipeline = pipeline or expand({"steps": ["tasks", "acceptance-tests", "implement"]}, "x")
        run = self.engine.start("repo", "DE-1", self.root, "main", validate(pipeline), self.source)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", TASKS + "VERDICT: READY\n")

    def leave(self, entries, code=CODE):
        folder = self.kept() / "hidden-tests"
        (folder / "tree" / "tests").mkdir(parents=True, exist_ok=True)
        (folder / "tree" / "tests" / "test_lock.py").write_text(f"def test_locks():\n{code}\n", encoding="utf-8")
        (folder / "manifest.json").write_text(json.dumps({"lines": entries}), encoding="utf-8")

    def finish(self, run, report="Line 1 has tests.\n\nVERDICT: READY\n"):
        (self.kept() / "acceptance-tests.md").write_text(report, encoding="utf-8")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def test_the_agent_is_told_where_the_tests_go_and_good_ones_move_on(self):
        run = self.writing()
        prompt = self.tools.prompts[-1][1]
        self.assertIn(f"{self.kept()}/hidden-tests/manifest.json", prompt)
        self.assertIn("`test` command, which gets one test's id as `$TEST`: none is set", prompt)
        self.leave(GOOD)
        run = self.finish(run)
        self.assertEqual((run.status, run.current["id"]), ("running", "implement"))

    def test_a_rejected_plan_is_revised_and_approved_before_tests_are_written(self):
        empty = self.root / "none"
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(empty), "WORKSHOP_PROMPTS": str(empty), "WORKSHOP_REPOS": str(empty)}):
            for name in ("M-high", "L-high"):
                with self.subTest(name):
                    self.setUp()
                    run = self.writing(profiles.build(name, profiles.shipped()[name]))
                    self.assertEqual(run.current["id"], "approve")
                    run = self.engine.reject(run, "Say less.")
                    self.assertEqual(run.current["id"], "tasks")
                    run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", TASKS + "VERDICT: READY\n")
                    self.assertEqual(run.current["id"], "approve")
                    self.assertFalse([p for _, p in self.tools.prompts if "hidden-tests/manifest.json" in p])
                    run = self.engine.approve(run)
                    self.assertEqual(run.current["id"], "acceptance-tests")

    def test_the_prompt_names_each_test_command_and_no_other_prompt_is_filled(self):
        folder = self.root / "mine"
        folder.mkdir()
        (folder / "implement.md").write_text("Say f'{test}'.\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(folder)}):
            run = self.engine.start("repo", "DE-1", self.root, "main", validate(expand({"steps": ["tasks", "acceptance-tests", "implement"]}, "x")), self.source, commands={"test": ["pytest $TEST", "bats t"]})
            run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", TASKS + "VERDICT: READY\n")
            self.assertIn("as `$TEST`: `pytest $TEST` then `bats t`", self.tools.prompts[-1][1])
            self.leave(GOOD)
            self.finish(run)
        self.assertIn("Say f'{test}'.", self.tools.prompts[-1][1])

    def test_only_the_other_agents_are_refused_the_folder(self):
        run = self.writing()
        writer = run.step_agent
        self.leave(GOOD)
        run = self.finish(run)
        rules = hidden.deny_rules(self.kept() / "hidden-tests")
        denied = lambda name: self.tools.launches[name].settings.get("permissions", {}).get("deny", [])  # noqa: E731
        self.assertFalse(set(rules) & set(denied(writer)))
        for name in ("ws-fd420d-de-1", run.step_agent):
            self.assertLessEqual(set(rules), set(denied(name)))

    def test_a_shared_builder_resumes_refused_after_their_writer_rewrote_the_local_settings(self):
        shared = {key: blocks()["tasks"][key] for key in ("model", "effort", "read_only", "tools")} | {"advisor": "opus", "fresh": False}
        steps = expand({"steps": ["tasks", "acceptance-tests", "implement"], "step": {"tasks": shared, "implement": shared}}, "x")
        run = self.writing(steps)
        self.leave(GOOD)
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        kept = len(self.tools.kept_launches)
        run = self.finish(run)
        self.assertEqual(self.tools.prompts[-1][0], "ws-fd420d-de-1")
        [launch] = self.tools.kept_launches[kept:]
        self.assertLessEqual(set(hidden.deny_rules(self.kept() / "hidden-tests")), set(launch.settings["permissions"]["deny"]))
        # Mid-run, so it keeps what the builder launched with, unlike a handover's.
        self.assertIs(launch.settings["autoMemoryEnabled"], False)
        self.assertIn(f"Edit(/{self.tools.work}/**)", launch.settings["permissions"]["deny"])

    def test_a_done_line_left_out_is_said_once_then_stops_the_run(self):
        run = self.writing()
        self.leave(GOOD[:1])
        run = self.finish(run)
        self.assertEqual((run.status, run.current["id"], run.phase), ("running", "acceptance-tests", "prompted"))
        self.assertIn("Done line 2 has neither tests nor a reason: The message reads well.", self.tools.prompts[-1][1])
        run = self.finish(run)
        self.assertEqual(run.status, "parked")
        self.assertIn("Done line 2", (self.kept() / "hidden-tests" / "stop-reason.md").read_text(encoding="utf-8"))

    def test_put_right_after_being_told_it_moves_on(self):
        run = self.writing()
        self.leave(GOOD[:1])
        run = self.finish(run)
        self.leave(GOOD)
        self.assertEqual(self.finish(run).current["id"], "implement")

    def test_a_report_with_test_code_in_it_is_not_taken(self):
        run = self.writing()
        self.leave(GOOD)
        run = self.finish(run, f"```\n{CODE.strip()}\n```\n\nVERDICT: READY\n")
        self.assertEqual(run.current["id"], "acceptance-tests")
        self.assertIn("take all test code out", self.tools.prompts[-1][1])
        self.assertEqual(self.finish(run, f"{CODE}\nVERDICT: READY\n").status, "parked")

    def test_a_test_may_quote_the_ticket_the_builder_reads(self):
        run = self.writing()
        ticket = "A locked account stays locked for a day."
        (self.kept() / "brief.md").write_text(f"# DE-1\n\n{ticket}\n", encoding="utf-8")
        self.leave(GOOD, code=f'''    """\n    {ticket}\n    """''')
        self.assertEqual(self.finish(run, f"{ticket}\n\nVERDICT: READY\n").current["id"], "implement")

    def test_a_new_round_starts_without_the_last_ones_tests(self):
        run = self.writing()
        self.leave(GOOD[:1])
        run = self.finish(self.finish(run))
        self.engine.retry(run)
        self.assertEqual(sorted(path.name for path in (self.kept() / "hidden-tests").iterdir()), ["stop-reason.md", "unfinished"])

    def test_blocked_stops_for_a_person_without_a_word_about_the_format(self):
        run = self.writing()
        run = self.finish(run, "Nothing to test against.\n\nVERDICT: BLOCKED\n")
        self.assertEqual(run.status, "parked")
        self.assertIn("No tests could be written", run.reason)


class Problems(Case):
    def found(self, entries, tasks=TASKS):
        folder = self.root / "hidden-tests"
        (folder / "tree").mkdir(parents=True, exist_ok=True)
        (folder / "tree" / "t.py").write_text("x\n", encoding="utf-8")
        (self.root / "outside.py").write_text("x\n", encoding="utf-8")
        link = folder / "tree" / "link.py"
        if not link.is_symlink():
            link.symlink_to(self.root / "outside.py")
        (folder / "manifest.json").write_text(entries if isinstance(entries, str) else json.dumps({"lines": entries}), encoding="utf-8")
        return hidden.problems(folder, tasks, "")

    def test_a_test_may_quote_what_the_builder_reads_anyway(self):
        folder = self.root / "hidden-tests"
        (folder / "tree").mkdir(parents=True)
        (folder / "manifest.json").write_text(json.dumps({"lines": [{"line": 1, "files": ["t.py"], "test": "t"}, {"line": 2, "reason": "r"}]}), encoding="utf-8")
        ticket = "A locked account stays locked for a day."
        for line in ("A locked account is refused (high confidence).", "A locked account is refused (high confidence). It stays locked after a restart.", ticket):
            with self.subTest(line=line):
                (folder / "tree" / "t.py").write_text(f'''"""\n{line}\n"""\n''', encoding="utf-8")
                self.assertEqual(hidden.problems(folder, TASKS, f"1. {line} Has tests.\n", ticket), [])

    def test_done_lines_are_read_under_the_headings_and_bullets_plans_use(self):
        for heading in ("Done when", "Done looks like", "What done looks like", "Done", "Done when (PR 1)", "Done looks like, and the test that shows each part"):
            with self.subTest(heading=heading):
                self.assertEqual(hidden.done_lines(f"## {heading}\n\n- a\n+ b\n  - nested\n* c\n1. d\n2) e\n\n## Risks\n\n- no\n"), ["a", "b - nested", "c", "d", "e"])
        numbered = "## Done when\n\nEach part has a test.\n\n1. a\n   - nested\n   Test: one\n2. b\n   Test: two\n"
        self.assertEqual(hidden.done_lines(numbered), ["a - nested Test: one", "b Test: two"])
        table = "## Done looks like\n\n| Outcome | Test |\n| :--- | ---: |\n| a `x\\|y` | one |\n\n| b | two |\n\n## Risks\n\n| R | S |\n|---|---|\n| no | no |\n"
        self.assertEqual(hidden.done_lines(table), ["a `x|y`", "b"])
        self.assertEqual(hidden.done_lines("## Risks\n\n- no\n"), [])
        self.assertIn("Done line 1 has neither", self.found([{"line": 2, "reason": "r"}], tasks="## Done looks like\n\n- a\n- b\n")[0])

    def test_a_deeper_done_heading_a_second_table_and_fenced_lines_add_no_done_lines(self):
        for name, tasks in (
            ("deeper heading", "#### Done when\n\n- sub\n\n## Done when\n\n- a\n- b\n"),
            ("second table", "## Done when\n\n| Line |\n|---|\n| a |\n\n| Outcome |\n|---|\n| b |\n"),
            ("fence", "## Done when\n\n- a\n\n```\n- not a line\n# nor a heading\n```\n\n- b\n"),
            ("fenced heading", "```\n## Done when\n\n- not a line\n```\n\n## Done when\n\n- a\n- b\n"),
            ("repeated separator", "## Done when\n\n| Line |\n|---|\n|---|\n| a |\n| b |\n"),
            ("blank row", "## Done when\n\n| Line |\n|---|\n| a |\n| |\n| b |\n"),
            ("fence left open", "## Done when\n\n- a\n- b\n\n## Notes\n\n```\nleft open\n"),
        ):
            with self.subTest(name):
                self.assertEqual(hidden.done_lines(tasks), ["a", "b"])
                self.assertEqual(self.found([{"line": 1, "reason": "r"}, {"line": 2, "reason": "r"}], tasks=tasks), [])
                self.assertEqual(self.found([{"line": 1, "reason": "r"}], tasks=tasks), ["Done line 2 has neither tests nor a reason: b"])

    def test_what_a_manifest_must_hold(self):
        good = {"line": 2, "reason": "Wording."}
        one = lambda **entry: [{"line": 1} | entry, good]  # noqa: E731
        self.assertEqual(self.found(one(files=["t.py"], test="t")), [])
        for entries in ("not json", "[]", [], one(), one(files=[], test="t"), one(files=["t.py"]), one(files=["t.py"], test=" "), one(reason=""), one(reason="r", test="t"),
                        one(files=["none.py"], test="t"), one(files=["../../outside.py"], test="t"), one(files=[str(self.root / "outside.py")], test="t"), one(files=["link.py"], test="t"),
                        [good, good], [{"line": 3, "reason": "r"}, good], [{"line": True, "reason": "r"}, good], ["line 1", good]):
            with self.subTest(entries=entries):
                self.assertTrue(self.found(entries))

    def test_a_plan_without_done_lines_checks_only_the_shape(self):
        self.assertEqual(self.found([{"line": 4, "reason": "r"}], tasks="# Plan\n"), [])
        self.assertTrue(self.found([], tasks="# Plan\n"))


if __name__ == "__main__":
    unittest.main()
