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

from workshop import cost  # noqa: E402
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
            return cost.touched(Path(tmp), START, START + until, SPOTS, {LINE}, lambda found: set(found) & set(known))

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
        self.assertEqual(self.scan([call("a", "Bash", command=command), output("a", denied, error=True)]), ([], [f"Bash: {command}"]))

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


class Flagged(Written):
    def reach(self, run, ask=False):
        self.tools.hidden_calls = ["Bash: cat hid*/tree/*"]
        self.leave(GOOD)
        run = self.finish(run)  # the writer's own round: never scanned
        self.assertFalse([e for e in self.engine.store.history() if e["type"] == "hidden_touched"])
        if ask:
            (self.kept() / "ask.md").write_text("Which?")
        self.tools.statuses[run.step_agent] = "idle"
        return self.engine.advance(run)

    def events(self):
        return [e for e in self.engine.store.history() if e["type"] == "hidden_touched"]

    def test_a_round_that_reached_them_logs_one_event_for_its_step(self):
        run = self.reach(self.writing())
        self.assertEqual([(e["step"], e["reached"], e["refused"]) for e in self.events()], [("implement", ["Bash: cat hid*/tree/*"], [])])
        self.assertNotIn("hidden", run.reason.lower())  # a flag, not a stop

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

    def test_a_pipeline_without_the_step_is_never_scanned(self):
        self.tools.hidden_calls = ["Bash: x"]
        run = self.engine.start("repo", "DE-1", self.root, "main", validate(expand({"steps": ["tasks", "implement"]}, "x")), self.source)
        self.finish_agent(run, "ws-de-1", "tasks", TASKS + "VERDICT: READY\n")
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
