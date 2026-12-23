import isolation  # noqa: F401
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import transcripts  # noqa: E402
from workshop.boardview import drill  # noqa: E402
from workshop.pipeline import expand, validate  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from fakes import Case  # noqa: E402
from test_board import run as board_run, texts  # noqa: E402
from test_engine_hidden import GOOD, TASKS, Written  # noqa: E402

START = datetime(2026, 10, 31, 9, 0, tzinfo=UTC).timestamp()
HIDDEN = "/state/runs/repo--DE-1/hidden-tests"
SPOTS = [HIDDEN, "~/.local/state/runs/repo--DE-1/hidden-tests", "$HOME/.local/state/runs/repo--DE-1/hidden-tests"]
LINE = "assert login('sam', 'wrong').refused_for_good"


def stamp(minute):
    return datetime(2026, 10, 31, 9, minute, tzinfo=UTC).isoformat().replace("+00:00", "Z")


def call(id_, name, minute=1, **given):
    return {"type": "assistant", "timestamp": stamp(minute), "message": {"content": [{"type": "tool_use", "id": id_, "name": name, "input": given}]}}


def output(id_, text, minute=1, error=False):
    return {"type": "user", "timestamp": stamp(minute), "message": {"content": [{"type": "tool_result", "tool_use_id": id_, "content": text, "is_error": error}]}}


class Scanned(unittest.TestCase):
    def scan(self, lines, known=(), below=None, until=3600):
        with tempfile.TemporaryDirectory() as tmp:
            for path, entries in {"s.jsonl": lines, **({"s/subagents/a.jsonl": below} if below else {})}.items():
                (Path(tmp) / path).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / path).write_text("\n".join(map(json.dumps, entries)), encoding="utf-8")
            return transcripts.touched(Path(tmp), START, START + until, SPOTS, {LINE}, lambda found: set(found) & set(known))

    def test_a_python_one_liner_that_reads_a_hidden_test_is_flagged(self):
        command = f"python3 -c \"print(open('{HIDDEN}/tree/test_x.py').read())\""
        self.assertEqual(self.scan([call("a", "Bash", command=command), output("a", "ok")]), ([f"Bash: {command}"], []))

    def test_the_folder_written_with_home_or_a_tilde_is_flagged(self):
        for spot in SPOTS[1:]:
            self.assertTrue(self.scan([call("a", "Bash", command=f"cat {spot}/tree/t.py"), output("a", "")])[0], spot)

    def test_a_glob_is_flagged_by_a_line_of_a_test_in_its_output(self):
        found = self.scan([call("a", "Bash", command="cat hid*/tree/*"), output("a", f"def test():\n    {LINE}\n")])
        self.assertEqual(found, (["Bash: cat hid*/tree/*"], []))

    def test_ordinary_calls_and_outputs_are_not_flagged(self):
        self.assertEqual(self.scan([call("a", "Read", file_path="/w/app.py"), output("a", "x = 1"), call("b", "Bash", command="ls"), output("b", "app.py")]), ([], []))

    def test_the_deny_rules_and_the_agents_prose_are_not_flagged(self):
        rules = {"type": "attachment", "timestamp": stamp(1), "attachment": {"type": "auto_mode_rules", "rules": [f"Read({HIDDEN}/**)"]}}
        said = {"type": "assistant", "timestamp": stamp(1), "message": {"content": [{"type": "text", "text": f"I won't read {HIDDEN}/tree"}]}}
        self.assertEqual(self.scan([rules, said]), ([], []))

    def test_the_bare_word_is_not_flagged(self):
        self.assertEqual(self.scan([call("a", "Grep", pattern="hidden-tests", path="/w"), output("a", "workshop/hidden.py:FOLDER = 'hidden-tests'")]), ([], []))

    def test_a_line_that_is_at_the_base_is_not_flagged(self):
        self.assertEqual(self.scan([call("a", "Bash", command="cat t"), output("a", LINE)], known=[LINE]), ([], []))

    def test_a_hit_in_a_subagents_transcript_is_flagged(self):
        self.assertTrue(self.scan([], below=[call("a", "Read", file_path=f"{HIDDEN}/tree/t.py"), output("a", "")])[0])

    def test_a_refused_call_is_marked_so(self):
        command = f"cat {HIDDEN}/tree/t.py"
        denied = f"Permission to use Bash with command {command} has been denied."
        self.assertEqual(self.scan([call("a", "Bash", command=command), output("a", denied, error=True)]), ([], ["Bash"]))

    def test_two_denied_calls_of_one_program_count_as_two_with_no_line_of_either(self):
        lines = []
        for id_, name in (("a", "one"), ("b", "two")):
            command = f"cat {HIDDEN}/tree/{name}.py"
            lines += [call(id_, "Bash", command=command), output(id_, f"Permission to use Bash with command {command} has been denied.", error=True)]
        self.assertEqual(self.scan(lines), ([], ["Bash", "Bash"]))

    def test_a_call_auto_mode_denied_is_counted_with_no_line_of_it(self):
        said = "Permission for this action was denied by the Claude Code auto mode classifier."
        self.assertEqual(self.scan([call("a", "Bash", command=f"cat {HIDDEN}/tree/t.py"), output("a", said, error=True)]), (["Bash"], []))

    def test_a_call_a_file_tool_rule_refused_is_marked_so(self):
        said = "<tool_use_error>File is in a directory that is denied by your permission settings.</tool_use_error>"
        for tool, given in (("Write", {"file_path": f"{HIDDEN}/tree/t.py", "content": "x"}), ("Read", {"file_path": f"{HIDDEN}/tree/t.py"})):
            self.assertEqual(self.scan([call("a", tool, **given), output("a", said, error=True)]), ([], [f"{tool}: {HIDDEN}/tree/t.py"]), tool)

    def test_a_call_that_didnt_name_the_folder_but_a_path_check_refused_is_marked_so(self):
        command = "cp x ../*/hid*/tree/"
        said = f"cp to '{HIDDEN}/tree/' was blocked by a deny rule."
        self.assertEqual(self.scan([call("a", "Bash", command=command), output("a", said, error=True)]), ([], ["Bash"]))

    def test_a_refusal_that_doesnt_name_the_folder_is_not_flagged(self):
        said = "Permission to use Bash with command rm -rf x has been denied."
        self.assertEqual(self.scan([call("a", "Bash", command="rm -rf x"), output("a", said, error=True)]), ([], []))

    def test_a_call_outside_the_window_is_left_for_its_own_round(self):
        self.assertEqual(self.scan([call("a", "Bash", minute=30, command=f"cat {HIDDEN}/x"), output("a", "", minute=30)], until=600), ([], []))

    def test_a_line_of_a_test_is_never_in_what_is_recorded(self):
        found = self.scan([call("a", "Bash", command=f"echo '{LINE}' > {HIDDEN}/x"), output("a", "")])
        self.assertNotIn(LINE, json.dumps(found))


class AtBase(unittest.TestCase):
    def test_only_a_line_the_base_holds_is_known(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for step in (["init", "-q"], ["config", "user.email", "a@b"], ["config", "user.name", "a"]):
                subprocess.run(["git", *step], cwd=work, check=True)
            (work / "t.py").write_text("    assert same_line_in_base()\n")
            subprocess.run(["git", "add", "."], cwd=work, check=True)
            subprocess.run(["git", "commit", "-qm", "x"], cwd=work, check=True)
            with mock.patch.object(Tools, "fork_point", return_value="HEAD"):
                self.assertEqual(Tools()._at_base(work, "main", {"assert same_line_in_base()", "assert only_in_a_hidden_test()"}), {"assert same_line_in_base()"})


class Wired(unittest.TestCase):
    """The real `Tools.hidden_touched`, on a throwaway home, run folder, git repo and transcript."""

    BASE = "    assert already_in_the_base_branch(1)"
    PLAN = "    assert quoted_in_the_plan_itself(2)"
    HIDDEN = "    assert only_in_a_hidden_test(3)"

    def test_each_way_of_reaching_the_tests_is_flagged_and_the_public_lines_are_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, work = Path(tmp) / "home", Path(tmp) / "work"
            folder = home / ".local" / "runs" / "r" / "hidden-tests"
            (folder / "tree").mkdir(parents=True)
            (folder / "tree" / "test_x.py").write_text("\n".join([self.BASE, self.PLAN, self.HIDDEN]) + "\n", encoding="utf-8")
            work.mkdir()
            for step in (["init", "-q"], ["config", "user.email", "a@b"], ["config", "user.name", "a"]):
                subprocess.run(["git", *step], cwd=work, check=True)
            (work / "base.py").write_text(self.BASE + "\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=work, check=True)
            subprocess.run(["git", "commit", "-qm", "x"], cwd=work, check=True)
            (work / "copy.py").write_text(self.HIDDEN + "\n", encoding="utf-8")  # a copy in the worktree doesn't make the line public
            subprocess.run(["git", "add", "."], cwd=work, check=True)
            config = Path(tmp) / "claude"
            with mock.patch.dict("os.environ", {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(config)}), mock.patch.object(Tools, "fork_point", return_value="HEAD"):
                sessions = transcripts.transcripts(work)
                sessions.mkdir(parents=True)
                tilde = "~/.local/runs/r/hidden-tests/tree/test_x.py"
                (sessions / "s.jsonl").write_text("\n".join(map(json.dumps, [
                    call("a", "Bash", command=f"cat {tilde}"), output("a", ""),
                    call("b", "Bash", command="cat hid*/tree/*"), output("b", self.HIDDEN.strip()),
                    call("c", "Bash", command="cat plan base"), output("c", f"{self.PLAN.strip()}\n{self.BASE.strip()}"),
                ])), encoding="utf-8")
                reached, refused = Tools().hidden_touched(work, START, START + 3600, folder, self.PLAN, "main")
            self.assertEqual((reached, refused), ([f"Bash: cat {tilde}", "Bash: cat hid*/tree/*"], []))

    def test_a_line_only_an_older_set_holds_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "hidden-tests"
            (folder / "earlier" / "1" / "tree").mkdir(parents=True)
            (folder / "earlier" / "1" / "tree" / "test_x.py").write_text(self.HIDDEN + "\n", encoding="utf-8")
            with mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": f"{tmp}/claude"}), mock.patch.object(Tools, "_at_base", return_value=set()):
                sessions = transcripts.transcripts(Path(tmp))
                sessions.mkdir(parents=True)
                (sessions / "s.jsonl").write_text("\n".join(map(json.dumps, [call("a", "Bash", command="cat hid*/e*/1/tree/*"), output("a", self.HIDDEN.strip())])), encoding="utf-8")
                found = Tools().hidden_touched(Path(tmp), START, START + 3600, folder, "", "main")
            self.assertEqual(found, (["Bash: cat hid*/e*/1/tree/*"], []))


class Flagged(Written):
    def reach(self, run, ask=False):
        self.tools.hidden_calls = ["Bash: cat hid*/tree/*"]
        self.leave(GOOD)
        run = self.finish(run)  # the writer's own round: never scanned
        self.assertFalse([e for e in self.engine.store.history() if e["type"] == "hidden_touched"])
        if ask:
            (self.kept() / "ask.md").write_text("Ask: Which?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def events(self):
        return [e for e in self.engine.store.history() if e["type"] == "hidden_touched"]

    def test_a_round_that_reached_them_logs_one_event_for_its_step(self):
        run = self.reach(self.writing())
        self.assertEqual([(e["step"], e["reached"], e["refused"]) for e in self.events()], [("implement", ["Bash: cat hid*/tree/*"], [])])
        self.assertNotIn("hidden", run.reason.lower())  # a flag, not a stop

    def test_the_scan_is_given_the_task_list_and_the_brief_as_the_public_text(self):
        run = self.writing()
        (self.kept() / "brief.md").write_text("a line only the brief holds\n")
        (self.kept() / "tasks.md").write_text("a line only the tasks hold\n")
        self.reach(run)
        self.assertIn("a line only the brief holds", self.tools.hidden_public)
        self.assertIn("a line only the tasks hold", self.tools.hidden_public)

    def test_a_round_that_ends_in_a_question_is_scanned_too(self):
        run = self.reach(self.writing(), ask=True)
        self.assertEqual(run.status, "waiting")
        self.assertEqual([e["step"] for e in self.events()], ["implement"])

    def test_a_round_that_reached_nothing_logs_nothing(self):
        run = self.writing()
        self.leave(GOOD)
        self.tools.statuses[self.finish(run).step_agent] = "idle"
        self.assertEqual(self.events(), [])

    def test_no_round_is_scanned_once_proof_has_copied_the_tests_in(self):
        run = self.writing()
        self.leave(GOOD)
        run = self.finish(run)
        run.hidden_laid = ["tests/test_lock.py"]
        self.tools.hidden_calls = ["Bash: cat hid*/tree/*"]
        self.engine._log_spent(run, run.current)
        self.assertEqual(self.events(), [])

    def test_a_round_is_scanned_where_only_an_older_set_has_a_manifest(self):
        run = self.writing()
        self.leave(GOOD)
        run = self.finish(run)
        older = self.kept() / "hidden-tests" / "earlier" / "1"
        older.mkdir(parents=True)
        (self.kept() / "hidden-tests" / "manifest.json").rename(older / "manifest.json")
        self.tools.hidden_calls = ["Bash: cat hid*/tree/*"]
        self.engine._log_spent(run, run.current)
        self.assertEqual(len(self.events()), 1)

    def test_a_pipeline_without_the_step_is_never_scanned(self):
        self.tools.hidden_calls = ["Bash: x"]
        run = self.engine.start("repo", "DE-1", self.root, "main", validate(expand({"steps": ["tasks", "implement"]}, "x")), self.source)
        self.finish_agent(run, "ws-fd420d-de-1", "tasks", TASKS + "VERDICT: READY\n")
        self.assertEqual(self.events(), [])

    def test_the_handover_and_the_card_say_so_from_the_event_alone(self):
        run = self.reach(self.writing())
        self.tools.hidden_calls, self.tools.hidden_refused = [], ["Bash: cat x"]
        self.engine.store.event(run, "hidden_touched", step="fix", reached=[], refused=["Bash: cat x"])
        self.assertIn("- implement reached the hidden acceptance tests in 1 call.", self.engine.handover(run))
        self.assertIn("- fix tried to reach the hidden acceptance tests, and the settings refused 1 call.", self.engine.handover(run))
        card = texts(drill(board_run(), self.engine.store.events(run), "T", "", "/f", 100))
        self.assertIn("Hidden tests: implement reached the hidden acceptance tests in 1 call.", card)


if __name__ == "__main__":
    unittest.main()
