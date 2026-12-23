"""The builder's set of tests, and the minutes a step spends on tests."""

import isolation  # noqa: F401
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from fakes import FakeThrottle, FakeTools, FakeSource
from workshop import profiles, transcripts
from workshop.engine import Engine
from workshop import engine_base
from workshop.engine_base import FULL_SUITE, OWN_TESTS
from workshop.features import test_minutes
from workshop.pipeline import load
from workshop.stats import stats, stats_data
from workshop.store import Store
from workshop.tools import HUNG

LIMIT = "Run a small set of tests"
MARKER = "zebra_marker"


def line(at, kind, content, **more):
    return {"type": kind, "timestamp": datetime.fromtimestamp(at, UTC).isoformat(), "message": {"content": content}, **more}


def call(at, name, command):
    return line(at, "assistant", [{"type": "tool_use", "id": name, "name": "Bash", "input": {"command": command}}])


def result(at, name, task="", said="ok", error=False):
    more = {"toolUseResult": {"backgroundTaskId": task}} if task else {}
    return line(at, "user", [{"type": "tool_result", "tool_use_id": name, "content": said, "is_error": error}], **more)


def notice(at, task):
    return line(at, "user", f"<task-notification><task-id>{task}</task-id></task-notification>", origin={"kind": "task-notification"})


class Case(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.now = 1000.0
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: self.now)
        self.commands = {"qa": "lint", "touched": {"tests/*.bats": "bats {files}", "tests/test_*.py": "python3 -m pytest -n 4 {files}"}}

    def at(self, step, **more):
        pipeline = load("ticket")
        by = {s["id"]: s for s in profiles.build("S-medium", profiles.shipped()["S-medium"])["steps"]}
        pipeline["steps"].insert(5, by["security"])
        run = self.engine.start("r", "1", self.root, "main", pipeline, self.source, commands=self.commands, **more)
        run.step, run.phase = run.index_of(step), ""
        return run

    def sent(self, run, step):
        return max(self.engine.store.files(run).glob(f"prompt-{step}-*.md"), key=lambda path: path.stat().st_mtime_ns).read_text(encoding="utf-8")


class Prompts(Case):
    def test_the_builder_gets_the_limit_and_the_commands_as_the_config_has_them(self):
        text = self.sent(self.engine.advance(self.at("implement")), "implement")
        self.assertIn(OWN_TESTS, text)
        self.assertIn("- `tests/*.bats`: `bats {files}`\n- `tests/test_*.py`: `python3 -m pytest -n 4 {files}`", text)

    def test_each_send_back_to_the_builder_says_the_same(self):
        for sender, prompt in (("qa", "fix-qa.md"), ("proof", "fix-proof.md"), ("ai-review", "fix.md"), ("security", "fix.md")):
            with self.subTest(sender=sender):
                run = self.at("implement", restart=True)
                run.next_prompt, run.sent_back = prompt, sender
                text = self.sent(self.engine.advance(run), "implement")
                self.assertIn(OWN_TESTS, text)
                self.assertIn("`python3 -m pytest -n 4 {files}`", text)

    def test_without_touched_the_limit_names_no_command_and_leaves_no_mark(self):
        del self.commands["touched"]
        text = self.sent(self.engine.advance(self.at("implement")), "implement")
        self.assertIn(OWN_TESTS, text)
        self.assertNotIn("{files}", text)
        self.assertNotIn("{own-tests}", text)

    def test_each_prompt_that_builds_and_tests_holds_the_limit(self):
        texts = {path.name: path.read_text(encoding="utf-8") for path in (Path(engine_base.__file__).parent / "prompts").glob("*.md")}
        others = {"ai-review.md", "ai-review-light.md", "ai-re-review.md", "ai-re-review-light.md", "independent-review.md", "second-check.md"}  # they review
        replies = {"reply-pr.md", "reply-replan.md"}  # they make small fixes, and say nothing of a full suite
        self.assertEqual({name for name, text in texts.items() if "{own-tests}" in text}, {name for name, text in texts.items() if FULL_SUITE in text} - others | replies | {"after-merge.md"})

    def test_the_agent_that_fixes_after_a_merge_gets_the_limit_and_the_commands(self):
        run = self.engine.start("r", "1", self.root, "main", load("ticket"), self.source, commands=self.commands)
        run.pipeline["steps"].append(dict(engine_base.AFTER_MERGE_STEP))
        run.step, run.phase, run.pr, run.merged_by = len(run.pipeline["steps"]) - 1, "", "https://github.com/o/r/pull/1", "person"
        text = self.sent(self.engine.advance(run), "after-merge")
        self.assertIn(OWN_TESTS, text)
        self.assertIn("- `tests/*.bats`: `bats {files}`", text)
        self.assertNotIn("{own-tests}", text)

    def test_the_diagnostic_in_place_of_a_fix_has_the_limit(self):
        run = self.at("implement")
        run.diagnosis, run.premises = {"implement": "asked"}, {"implement": [{"premise": "a"}, {"premise": "b"}]}
        run.premise_round = ["fix-qa.md", "qa"]
        text = self.sent(self.engine.advance(run), "implement")
        self.assertIn("Two fixes have failed", text)
        self.assertIn(OWN_TESTS, text)
        self.assertNotIn("{own-tests}", text)

    def test_reviewers_are_not_told(self):
        for step in ("ai-review", "security"):
            with self.subTest(step=step):
                self.assertNotIn(LIMIT, self.sent(self.engine.advance(self.at(step, restart=True)), step))


class Timing(unittest.TestCase):
    def timed(self, *lines, commands=None, since=100.0, until=1000.0):
        folder = Path(tempfile.mkdtemp())
        (folder / "a.jsonl").write_text("".join(json.dumps(each) + "\n" for each in lines), encoding="utf-8")
        return transcripts.timed(folder, since, until, test_minutes.picker(commands or {}))

    def test_a_background_call_counts_until_its_notice(self):
        self.assertEqual(self.timed(call(200, "a", "pytest"), result(201, "a", task="t1"), notice(500, "t1")), [(200, 500)])

    def test_a_stopped_background_call_counts_until_the_stop(self):
        stop = line(300, "user", "stopped", toolUseResult={"task_id": "t1", "task_type": "local_bash"})
        self.assertEqual(self.timed(call(200, "a", "pytest"), result(201, "a", task="t1"), stop), [(200, 300)])

    def test_a_call_still_running_counts_to_the_end_only_if_this_round_began_it(self):
        self.assertEqual(self.timed(call(200, "a", "pytest"), result(201, "a", task="t1")), [(200, 1000)])
        self.assertEqual(self.timed(call(20, "a", "pytest"), result(21, "a", task="t1")), [])

    def test_a_refused_call_never_ran(self):
        said = "Permission to use Bash with command pytest has been denied."
        self.assertEqual(self.timed(call(200, "a", "pytest"), result(300, "a", said=said, error=True)), [])

    def test_a_failed_run_counts(self):
        self.assertEqual(self.timed(call(200, "a", "pytest"), result(300, "a", said="Exit code 1", error=True)), [(200, 300)])

    def test_what_runs_tests(self):
        runs = test_minutes.picker({"touched": {"*": "cd x && npx vitest run {files}"}, "test": 'cd y && ./check.sh "$TEST"', "qa": ["./lint.sh", "cargo test"]})
        for command in ("pytest -q", "cd a && PYTHONPATH=.:t python3 -m unittest t.x > out 2>&1; tail out", "bats tests/", "npm run test", "uvx --with pytest-xdist==3.9.0 pytest@9.2.0 -n auto t",
                        "workshop suite -- timeout 60 bats t", "for f in a b; do python3 -m unittest $f; done", "python3 tests/test_a.py", "npx vitest run a", "./check.sh a", "cargo test", "echo \\\n  && pytest", "echo \\# ; pytest", "echo '# x' && pytest", "pytest -q  # the repo's tests"):
            self.assertTrue(runs(command), command)
        for command in ("grep -rn pytest .", "echo '; pytest'", "cat <<'EOF' > n\npytest\nEOF", "# pytest\nls", "pip install pytest", "uv run --with pytest ruff check", "cd x", "./lint.sh", "python3 -c 'import unittest'", "echo 'open"):
            self.assertFalse(runs(command), command)


class Figures(Case):
    def test_a_round_logs_the_minutes_of_overlapping_calls_once_and_no_command(self):
        folder = self.root / "said"
        folder.mkdir()
        lines = [call(1010, "a", f"pytest -k {MARKER}"), call(1040, "b", f"bats {MARKER}"), result(1070, "a"), result(1100, "b"), call(1100, "c", "grep pytest ."), result(1300, "c")]
        (folder / "a.jsonl").write_text("".join(json.dumps(each) + "\n" for each in lines), encoding="utf-8")
        self.tools.timed_calls = lambda work, since, until, wanted: transcripts.timed(folder, since, until, wanted)
        run = self.engine.advance(self.at("implement"))
        self.now = 1400.0
        self.engine._log_spent(run, run.pipeline["steps"][run.step])
        events = self.engine.store.history()
        (tested,) = [e for e in events if e["type"] == "tested"]
        self.assertEqual((tested["step"], tested["minutes"], tested["calls"]), ("implement", 1.5, 2))
        self.assertNotIn(MARKER, json.dumps(events) + stats(events) + json.dumps(stats_data(events)))

    def test_qa_counts_its_own_run_from_when_it_left_the_line(self):
        del self.commands["touched"]
        run = self.engine.advance(self.at("qa"))
        files = self.engine.store.files(run)
        (files / "qa.line").write_text("1060", encoding="utf-8")
        (files / "qa.exit").write_text("0", encoding="utf-8")
        self.now = 1180.0
        self.engine.advance(run)
        events = self.engine.store.history()
        self.assertEqual([(e["step"], e["minutes"]) for e in events if e["type"] == "tested"], [("qa", 2.0)])
        self.assertEqual(stats_data(events)["test_minutes_by_step"], {"qa": {"minutes": 2.0, "calls": 1}})
        self.assertIn("  qa: 2.0 min, 1 calls", stats(events))

    def test_a_qa_run_that_never_ends_still_logs_its_minutes(self):
        del self.commands["touched"]
        for how, code in (("past its limit", ""), ("hung", str(HUNG))):
            with self.subTest(how=how):
                self.now = 1000.0
                run = self.engine.advance(self.at("qa", restart=True))
                files = self.engine.store.files(run)
                (files / "qa.line").write_text("1060", encoding="utf-8")
                if code:
                    (files / "qa.exit").write_text(code, encoding="utf-8")
                    os.utime(files / "qa.exit", (1180, 1180))
                    self.now = 1500.0
                else:
                    self.now = 100000.0
                before = len(self.engine.store.history())
                self.engine.advance(run)
                logged = [(e["step"], e["minutes"]) for e in self.engine.store.history()[before:] if e["type"] == "tested"]
                self.assertEqual(logged, [("qa", 2.0 if code else 1649.0)])


if __name__ == "__main__":
    unittest.main()
