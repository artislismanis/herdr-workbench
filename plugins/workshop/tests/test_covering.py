import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.covering import MOST, commands  # noqa: E402
from workshop.engine import Engine, Park  # noqa: E402
from workshop.engine_base import FULL_SUITE  # noqa: E402
from workshop.launch import bad_commands  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.tools import Tools, script  # noqa: E402
from fakes import Case, FakeSource, FakeThrottle, FakeTools  # noqa: E402

TOUCHED = {"tests/*.bats": "bats {files}", "py/test_*.py": "pytest {files}"}
PROMPTS = Path(__file__).resolve().parents[1] / "workshop" / "prompts"


class Files(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q"], cwd=self.work, check=True)
        self.write(".gitignore", "junk/\n")

    def write(self, path, text=""):
        (self.work / path).parent.mkdir(parents=True, exist_ok=True)
        (self.work / path).write_text(text, encoding="utf-8")

    def picked(self, *changed, touched=TOUCHED):
        return commands(self.work, touched, {pattern: Tools().listed(self.work, pattern) for pattern in touched}, list(changed))

    def test_a_changed_test_file_always_runs_and_a_deleted_one_is_left_out(self):
        self.write("tests/a.bats")
        self.write("py/test_b.py")
        said, *ran = self.picked("tests/a.bats", "tests/gone.bats", "py/fakes.py")
        self.assertEqual(ran, ["bats tests/a.bats", "# No test file to run for py/test_*.py, so its command is skipped."])
        self.assertIn("1 changed test file and 0 of the 0 that cover", said)
        self.assertIn("CI runs all 2.", said)

    def test_a_code_change_runs_the_tests_that_import_it_name_it_or_share_its_name(self):
        self.write("py/test_import.py", "from app import store, tools\n")
        self.write("py/test_tools_more.py")
        self.write("py/test_word.py", "# the tools we use\nself.tools.go()\n")
        self.write("tests/run.bats", 'run "$ROOT/bin/wt-open" x\n')
        self.write("tests/other.bats", "run wt-open-all\n")
        self.assertEqual(self.picked("app/tools.py", "bin/wt-open")[1:], ["bats tests/run.bats", "pytest py/test_tools_more.py py/test_import.py"])

    def test_a_changed_helper_runs_the_tests_that_import_it(self):
        self.write("py/test_a.py", "from fakes import Case\n")
        self.assertEqual(self.picked("py/fakes.py")[2], "pytest py/test_a.py")

    def test_past_the_cap_the_closest_run_and_the_rest_are_named_for_ci(self):
        for number in range(MOST + 5):
            self.write(f"py/test_n{number:02}.py", "import engine\n")
        self.write("py/test_engine.py")
        self.write("py/test_edited.py")
        said, _, ran = self.picked("app/engine.py", "py/test_edited.py")
        self.assertEqual(len(ran.split()) - 1, MOST + 1)  # a changed one is on top of the cap
        self.assertTrue(ran.startswith("pytest py/test_edited.py py/test_engine.py "))
        self.assertIn(f"{MOST} of the {MOST + 6} that cover changed code", said)
        self.assertIn(f"Left to CI: py/test_n{MOST - 1:02}.py", said)

    def test_no_test_for_the_change_is_said(self):
        self.write("tests/a.bats")
        said, *rest = self.picked("app/lonely.py")
        self.assertIn("0 changed test files and 0 of the 0 that cover changed code", said)
        self.assertTrue(all(one.startswith("# ") for one in rest))

    def test_a_files_name_is_never_run_as_shell(self):
        odd = "py/test_a'b $(touch hit)\ntouch hit;.py"
        self.write(odd, "import engine\n")
        self.write("-x.py")
        got = self.picked(odd, "-x.py", touched={"py/test_*.py": "printf '%s|' {files}", "*.py": "echo {files}"})
        done = subprocess.run(["sh", "-c", script(got)], cwd=self.work, capture_output=True, text=True, check=True)
        self.assertIn(f"{odd}|", done.stdout)
        self.assertIn("\n./-x.py\n", done.stdout)
        self.assertFalse((self.work / "hit").exists())

        for number in range(MOST + 1):
            self.write(f"py/test_{number}\ntouch hit;.py", "import engine\n")
        subprocess.run(["sh", "-c", script(self.picked("app/engine.py", touched={"py/test_*.py": "true {files}"}))], cwd=self.work, capture_output=True, check=True)
        self.assertFalse((self.work / "hit").exists())

    def test_only_files_git_knows_or_would_add_are_tests(self):
        self.write("junk/test_a.py")
        self.write("deep/er/test_b.py")
        self.assertEqual(Tools().listed(self.work, "**/test_*.py"), ["deep/er/test_b.py"])


class Config(unittest.TestCase):
    def check(self, touched, qa="lint"):
        return bad_commands({"repos": {"r": {"commands": {"touched": touched} | ({"qa": qa} if qa else {})}}})

    def test_a_bad_setting_is_named_at_startup(self):
        self.assertEqual(self.check(TOUCHED), "")
        for bad in ("bats", ["bats {files}"], {}, {"tests/*.bats": "bats tests/"}, {"tests/*.bats": ["bats {files}"]}, {" ": "bats {files}"}, {"/tests/*": "bats {files}"}):
            self.assertIn("repos.r.commands.touched ", self.check(bad), bad)
        self.assertIn("needs a qa command", self.check(TOUCHED, qa=""))


class Runs(Case):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.now = 1000.0
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: self.now)
        self.commands = {"qa": "lint", "touched": {"tests/*.bats": "bats {files}"}}

    def at(self, step, pipeline=None, **more):
        run = self.engine.start("r", "1", self.root, "main", pipeline or load("ticket"), self.source, commands=self.commands, **more)
        run.step, run.phase = run.index_of(step), ""
        return run

    def test_qa_runs_the_quick_checks_and_the_touched_tests(self):
        run = self.at("qa")
        work = Path(run.worktree)
        (work / "tests").mkdir(parents=True, exist_ok=True)
        (work / "tests" / "a.bats").write_text("", encoding="utf-8")
        self.tools.listed = lambda work, pattern: ["tests/a.bats"]
        self.tools.touched_files = ["tests/a.bats"]
        self.engine.advance(run)
        quick, said, ran = self.tools.commands[-1]
        self.assertEqual((quick, ran), ("lint", "bats tests/a.bats"))
        self.assertIn("1 changed test file", said)
        self.assertEqual(self.tools.touched_between[0], "abc123")

    def test_qa_takes_the_line_for_full_suites_only_where_it_runs_one(self):
        self.tools.listed = lambda work, pattern: []
        for touched in (False, True):
            with self.subTest(touched=touched):
                commands = self.commands if touched else {"qa": "lint"}
                run = self.engine.start("r", "1", self.root, "main", load("ticket"), self.source, commands=commands, restart=touched)
                run.step, run.phase = run.index_of("qa"), ""
                with mock.patch.object(self.tools, "start_command", wraps=self.tools.start_command) as started:
                    run = self.engine.advance(run)
                self.assertEqual("line" in started.call_args.kwargs, not touched)
                self.assertEqual((self.engine.store.files(run) / "qa.line").exists(), not touched)  # one left from before would date the time limit
        self.now += 46 * 60
        self.engine.advance(run)
        self.assertEqual(self.tools.stopped, [4242])  # the limit counts from the start

    def test_a_ticket_whose_pipeline_never_watches_ci_is_refused(self):
        with self.assertRaisesRegex(Park, "no `ci` step after `qa`"):
            self.at("qa", load("gated"))
        self.commands.pop("touched")
        self.at("qa", load("gated"))

    def test_prompts_name_test_files_only_where_the_setting_is_on(self):
        for touched in (True, False):
            if not touched:
                self.commands.pop("touched")
            run = self.engine.advance(self.at("implement", **({} if touched else {"restart": True})))
            sent = max(self.engine.store.files(run).glob("prompt-implement-*.md"), key=lambda path: path.stat().st_mtime_ns).read_text(encoding="utf-8")
            self.assertEqual("Never run the full test suite" in sent, touched)
            self.assertEqual("workshop suite --" in sent, not touched)

    def test_the_ci_fix_is_told_how_to_read_a_failed_job_while_others_run(self):
        self.assertIn("/actions/jobs/<job>/logs", (PROMPTS / "fix-ci.md").read_text(encoding="utf-8"))

    def test_every_prompt_that_speaks_of_a_full_suite_uses_the_line_that_gets_swapped(self):
        said = [path for path in PROMPTS.glob("*.md") if "workshop suite" in path.read_text(encoding="utf-8")]
        self.assertGreater(len(said), 10)
        for path in said:
            self.assertEqual(path.read_text(encoding="utf-8").count("workshop suite"), path.read_text(encoding="utf-8").count(FULL_SUITE), path.name)


if __name__ == "__main__":
    unittest.main()
