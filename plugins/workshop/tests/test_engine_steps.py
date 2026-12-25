import isolation  # noqa: F401
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import lead, rules, tick, transcripts, workstreams  # noqa: E402
from workshop.features.status import show_status  # noqa: E402
from workshop.engine import CUT_OFF, RETRY_AFTER, STEP_TIMEOUT, Engine  # noqa: E402
from workshop.engine_base import sharing  # noqa: E402
from workshop.pipeline import expand, high_risk, load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import Comment, MarkdownSource  # noqa: E402
from workshop.store import FOCUS, Run, Store, run_fields  # noqa: E402
from workshop.throttle import Throttle  # noqa: E402
from workshop.tools import Tools  # noqa: E402
from workshop.tools import HUNG, CommitRefused, Tools  # noqa: E402
from fakes import Case, FakeSource, FakeThrottle, FakeTools, TEMPLATE, to_draft  # noqa: E402


class Commands(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = FakeTools(self.root), FakeSource()
        self.now = 1000.0
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: self.now)
        self.steps = {"name": "x", "steps": [{"id": "work", "kind": "agent", "prompt": "implement.md"}, {"id": "qa", "kind": "command", "verdict": ["PASS", "FAILED"], "then": {"FAILED": {"goto": "work", "max": 1, "prompt": "fix-qa.md"}}, "minutes": 5}, {"id": "after", "kind": "gate", "report": "qa"}]}

    def at_qa(self, commands):
        run = self.engine.start("r", "1", self.root, "main", self.steps, self.source, commands=commands)
        run.step, run.phase = 1, ""
        return self.engine.advance(run)

    def end(self, run, code):
        (self.engine.store.files(run) / "qa.exit").write_text(f"{code}\n", encoding="utf-8")
        return self.engine.advance(run)

    def test_a_repo_without_the_command_skips_it_and_says_so(self):
        run = self.at_qa({})
        self.assertEqual(run.current["id"], "after")
        done = [e for e in self.engine.store.events(run) if e.get("step") == "qa"]
        self.assertEqual(done[-1]["verdict"], "SKIPPED")
        self.assertNotIn("peak_context", done[-1])

    def test_it_runs_in_the_background_and_waits(self):
        run = self.at_qa({"qa": "make test"})
        self.assertEqual(self.tools.commands, ["make test"])
        self.assertEqual((run.current["id"], run.phase), ("qa", "prompted"))
        self.assertEqual(self.tools.then, "workshop advance")
        run = self.engine.advance(run)
        self.assertEqual(self.tools.commands, ["make test"])

    def test_waiting_in_line_is_not_time_against_the_limit(self):
        run = self.at_qa({"qa": "x"})
        (self.engine.store.files(run) / "qa.line").write_text("", encoding="utf-8")  # another suite has the line
        self.now += 3600
        self.assertEqual(self.engine.advance(run).status, "running")
        (self.engine.store.files(run) / "qa.line").write_text(str(self.now), encoding="utf-8")
        self.now += 299
        self.assertEqual(self.engine.advance(run).status, "running")
        self.now += 2
        self.engine.advance(run)
        self.assertEqual(self.tools.stopped, [4242])

    def status(self):
        line = {"command": "bats", "since": self.now, "folder": "/elsewhere"}
        out = io.StringIO()
        with mock.patch("workshop.suite.holding", side_effect=lambda: dict(line)), contextlib.redirect_stdout(out):
            show_status(self.engine, {})
            text = out.getvalue()
            show_status(self.engine, {}, as_json=True)
        return [one for one in text.splitlines() if one.startswith("waits ")], json.loads(out.getvalue()[len(text):])["suite_waits"]

    def test_status_says_which_qa_waits_for_what_and_for_how_long(self):
        run = self.at_qa({"qa": "x"})
        files, since = self.engine.store.files(run), self.now
        self.assertEqual(self.status(), ([], []))  # it has the line
        (files / "qa.line").write_text("", encoding="utf-8")
        self.now += 7200
        self.assertEqual(self.status(), (["waits    r/1 qa has waited 2h in the line for full test suites, behind /elsewhere with bats"], [{"run": "r/1", "since": since, "behind": "/elsewhere", "command": "bats"}]))
        self.tools.dead = {4242}
        self.assertEqual(self.status(), ([], []))
        self.tools.dead = set()
        (files / "qa.exit").write_text("0\n", encoding="utf-8")
        self.assertEqual(self.status(), ([], []))

    def test_a_preflight_beside_an_old_line_file_is_not_a_wait(self):
        run = self.at_qa({"qa": "x", "preflight": "login"})
        (self.engine.store.files(run) / "qa.line").write_text("", encoding="utf-8")
        self.assertTrue(run.preflighting)
        self.assertEqual(self.status(), ([], []))

    def test_a_pass_moves_on(self):
        self.assertEqual(self.end(self.at_qa({"qa": "x"}), 0).current["id"], "after")

    def test_a_failure_goes_back_with_its_own_prompt(self):
        run = self.end(self.at_qa({"qa": "x"}), 1)
        self.assertEqual(run.current["id"], "work")
        self.assertIn("checks failed", self.tools.prompts[-1][1])

    def back_at_qa_with_the_same_files(self):
        self.tools.snapshot = lambda work: "same"
        run = self.end(self.at_qa({"qa": "x"}), 1)
        run.step, run.phase = 1, ""
        return self.engine.advance(run)

    def test_a_fix_that_changed_no_files_parks_before_qa_runs_again(self):
        run = self.back_at_qa_with_the_same_files()
        self.assertEqual((run.status, self.tools.commands), ("parked", ["x"]))
        self.assertIn("changed no files", run.reason)

    def test_a_retry_runs_qa_again_on_the_same_files(self):
        run = self.engine.retry(self.back_at_qa_with_the_same_files())
        self.assertEqual((run.status, self.tools.commands), ("running", ["x", "x"]))

    def test_rounds_of_failure_run_out_and_park(self):
        run = self.at_qa({"qa": "x"})
        run.loops["qa"] = 1
        run = self.end(run, 1)
        self.assertEqual(run.status, "parked")
        self.assertIn("still says FAILED", run.reason)

    def test_past_its_time_it_stops_runs_once_more_then_parks(self):
        run = self.at_qa({"qa": "x"})
        self.now += 301
        run = self.engine.advance(run)
        self.assertEqual((run.status, self.tools.commands), ("running", ["x"]))  # the stopped one may still be cleaning up
        self.now += 60
        run = self.engine.advance(run)
        self.assertEqual((run.phase, self.tools.commands), ("prompted", ["x", "x"]))
        self.now += 301
        run = self.engine.advance(run)
        self.assertEqual(run.status, "parked")
        self.assertEqual(self.tools.stopped, [4242, 4242])
        self.assertTrue(lead.stopped(run))  # nothing changed, so the lead agent may try it again

    def stopped(self):
        run = self.at_qa({"qa": "x"})
        run.phase, run.status, run.reason = "", "parked", "qa failed"
        self.engine.store.save(run)
        return run

    def test_guidance_on_a_retry_reaches_the_next_agent(self):
        run = self.stopped()
        self.engine.retry(run, "It's the environment")
        self.assertIn("It's the environment", (self.engine.store.files(run) / "answers.md").read_text(encoding="utf-8"))

    def test_a_note_on_a_pass_reaches_the_next_agent(self):
        run = self.stopped()
        self.engine.accept(run, "Known flake")
        self.assertIn("Known flake", (self.engine.store.files(run) / "answers.md").read_text(encoding="utf-8"))

    def test_a_retry_runs_it_again_and_keeps_the_last_output(self):
        run = self.at_qa({"qa": "x"})
        files = self.engine.store.files(run)
        (files / "qa.md").write_text("old", encoding="utf-8")
        run.phase, run.status = "", "parked"
        self.engine.store.save(run)
        self.engine.retry(run)
        self.assertEqual(len(self.tools.commands), 2)
        self.assertEqual((files / "qa-1.md").read_text(encoding="utf-8"), "old")

    def preflighted(self, run, code, output="Code ABCD-1234 for you@example.com\n"):
        files = self.engine.store.files(run)
        (files / "qa.md").write_text(output, encoding="utf-8")
        (files / "qa.preflight").write_text(f"{code}\n", encoding="utf-8")
        return self.engine.advance(run)

    def test_a_failing_preflight_parks_as_a_login_and_sends_nothing_back(self):
        run = self.at_qa({"qa": "make test", "preflight": "login"})
        self.assertEqual((self.tools.commands, run.phase, run.preflighting), (["login"], "prompted", True))
        sent = len(self.tools.prompts)
        run = self.preflighted(run, 1)
        self.assertEqual((run.status, run.current["id"], run.phase, run.preflighting), ("parked", "qa", "", False))
        self.assertTrue(run.reason.startswith("login: preflight failed"))
        self.assertIn("qa.md", run.reason)
        self.assertEqual((self.tools.commands, len(self.tools.prompts), run.loops.get("qa")), (["login"], sent, None))
        self.assertFalse([text for text in self.source.reports if "ABCD-1234" in text])
        self.assertFalse([e for e in self.engine.store.events(run) if e.get("step") == "qa"])
        run = self.engine.retry(run)
        self.assertEqual(self.tools.commands, ["login", "login"])
        run = self.preflighted(run, 0)
        self.assertEqual(self.tools.commands, ["login", "login", "make test"])
        self.assertEqual((run.status, run.phase, run.preflighting), ("running", "prompted", False))
        self.assertEqual([e["state"] for e in self.engine.store.events(run) if e.get("step") == "qa" and e["type"] == "step"], ["running"])
        self.assertEqual(self.end(run, 0).current["id"], "after")

    def test_a_preflight_that_hangs_is_stopped(self):
        run = self.at_qa({"qa": "x", "preflight": "login"})
        self.now += 119
        self.assertEqual(self.engine.advance(run).status, "running")
        self.now += 2
        run = self.engine.advance(run)
        self.assertTrue(run.reason.startswith("login: preflight didn't finish in 2 minutes"))
        self.assertEqual((self.tools.stopped, self.tools.commands, run.phase, run.preflighting), ([4242], ["login"], "", False))

    def test_a_qa_whose_process_died_twice_parks_at_the_next_tick(self):
        run = self.at_qa({"qa": "x"})
        run.ruled["qa:process died"] = 1  # the rule has had its go
        self.tools.dead = {4242}
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.phase, run.command_pid, run.preflighting, self.tools.stopped), ("parked", "", 0, False, [4242]))
        self.assertTrue(run.reason.startswith("qa process died without an exit code. See "))
        self.assertNotIn("time limit", run.reason)
        self.assertEqual(rules.match(run.reason, run.reason_code), rules.DIED)
        self.assertTrue(lead.stopped(run))
        self.assertFalse([e for e in self.engine.store.events(run) if e.get("verdict") == "FAILED"])
        self.tools.dead = set()
        run = self.engine.retry(run)
        self.assertEqual((run.status, run.phase, self.tools.commands), ("running", "prompted", ["x", "x"]))

    def test_a_qa_that_died_past_its_limit_says_it_died(self):
        run = self.at_qa({"qa": "x"})
        self.tools.dead = {4242}
        self.now += 301
        self.assertEqual(self.engine.advance(run).ruled, {"qa:process died": 1})

    def test_a_qa_that_ends_with_its_exit_file_between_the_checks_still_finished(self):
        run = self.at_qa({"qa": "x"})
        file = self.engine.store.files(run) / "qa.exit"
        self.tools.running = lambda pid: file.write_text("0\n", encoding="utf-8") and False
        self.assertEqual(self.engine.advance(run).current["id"], "after")

    def test_a_qa_that_died_after_changing_files_waits_for_you(self):
        self.tools.touched_files = ["uv.lock"]
        run = self.at_qa({"qa": "x"})
        self.tools.dead = {4242}
        run = self.engine.advance(run)
        self.assertIn("- uv.lock", (self.engine.store.files(run) / "qa.md").read_text(encoding="utf-8"))
        self.assertIn("changed files, which would land in the PR", run.reason)
        self.assertEqual(lead.stopped(run), "")

    def test_a_qa_that_died_whose_files_cant_be_checked_says_so(self):
        run = self.at_qa({"qa": "x"})
        self.tools.touched = mock.Mock(side_effect=ToolError("a file went away"))
        self.tools.dead = {4242}
        run = self.engine.advance(run)
        self.assertIn("couldn't check whether it changed files", run.reason)
        self.assertEqual(lead.stopped(run), "")

    def test_a_command_with_no_pid_never_reads_as_dead(self):
        run = self.at_qa({"qa": "x"})
        run.command_pid = 0
        self.tools.dead = {0}
        self.assertEqual(self.engine.advance(run).status, "running")

    def test_a_preflight_whose_process_died_parks_with_the_person(self):
        run = self.at_qa({"qa": "make test", "preflight": "login"})
        self.tools.dead = {4242}
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.phase, run.command_pid, run.preflighting, self.tools.stopped, self.tools.commands), ("parked", "", 0, False, [4242], ["login"]))
        self.assertIn("preflight process died", run.reason)
        self.assertIn("qa never ran", run.reason)
        self.assertFalse(run.reason.startswith("login:"))
        self.assertEqual((rules.match(run.reason, run.reason_code), lead.stopped(run)), (None, ""))

    def test_a_preflight_that_ends_with_its_file_between_the_checks_still_finished(self):
        run = self.at_qa({"qa": "make test", "preflight": "login"})
        file = self.engine.store.files(run) / "qa.preflight"
        self.tools.running = lambda pid: file.write_text("0\n", encoding="utf-8") and False
        run = self.engine.advance(run)
        self.assertEqual((run.status, self.tools.commands), ("running", ["login", "make test"]))

    def test_a_preflight_that_ended_with_a_failing_file_is_a_login(self):
        run = self.at_qa({"qa": "make test", "preflight": "login"})
        file = self.engine.store.files(run) / "qa.preflight"
        self.tools.running = lambda pid: file.write_text("1\n", encoding="utf-8") and False
        self.assertTrue(self.engine.advance(run).reason.startswith("login: preflight failed"))

    def test_preflight_goes_only_before_a_qa_that_runs(self):
        run = self.at_qa({"preflight": "login"})
        self.assertEqual((run.current["id"], self.tools.commands), ("after", []))
        self.steps["steps"][1]["id"] = "logs"
        del self.steps["steps"][1]["then"]
        run = self.engine.start("r", "2", self.root, "main", self.steps, self.source, commands={"logs": ["a", "b"], "preflight": "login"})
        run.step, run.phase = 1, ""
        run = self.engine.advance(run)
        self.assertEqual(self.tools.commands, [["a", "b"]])
        self.assertEqual((run.qa_tree, self.engine.store.load("r", "2").commands["logs"]), ("", ["a", "b"]))

    def test_a_qa_that_changes_files_fails_and_names_them(self):
        self.tools.touched_files = ["uv.lock"]
        run = self.at_qa({"qa": "x"})
        tree, files = run.qa_tree, self.engine.store.files(run)
        run = self.end(run, 0)
        before, after = self.tools.touched_between
        self.assertEqual((run.current["id"], before), ("work", tree))
        self.assertNotEqual(before, after)
        report = (files / "qa.md").read_text(encoding="utf-8")
        self.assertIn("- uv.lock", report)
        self.assertIn(f"git diff {before} {after}", report)
        self.assertIn(f"git show {before}:<path>", report)
        self.assertEqual([e["verdict"] for e in self.engine.store.events(run) if e.get("step") == "qa" and e.get("state") == "done"], ["FAILED"])

    def test_a_qa_past_its_time_names_the_files_it_changed_and_waits_for_you(self):
        self.tools.touched_files = ["uv.lock"]
        run = self.at_qa({"qa": "x"})
        self.now += 301
        run = self.engine.advance(run)
        self.assertIn("- uv.lock", (self.engine.store.files(run) / "qa.md").read_text(encoding="utf-8"))
        self.assertIn("time limit", run.reason)
        self.assertEqual((run.status, lead.stopped(run)), ("parked", ""))

    def test_a_qa_past_its_time_whose_files_cant_be_checked_waits_for_you(self):
        run = self.at_qa({"qa": "x"})
        self.tools.touched = mock.Mock(side_effect=ToolError("a file went away"))
        self.now += 301
        run = self.engine.advance(run)
        self.assertIn("time limit", run.reason)
        self.assertEqual((run.status, lead.stopped(run)), ("parked", ""))

    def test_changed_files_with_no_round_to_fix_them_wait_for_you(self):
        del self.steps["steps"][1]["then"]
        self.tools.touched_files = ["uv.lock"]
        run = self.end(self.at_qa({"qa": "x"}), 0)
        self.assertEqual((run.status, lead.stopped(run)), ("parked", ""))

    def test_a_review_leaves_new_files_alone(self):
        self.tools.touched_files = ["coverage.xml"]
        run = self.at_qa({"qa": "x"})
        run.reviewing = True
        self.assertEqual(self.end(run, 0).current["id"], "after")

    def test_a_run_from_before_the_clean_tree_check_skips_it(self):
        self.tools.touched_files = ["uv.lock"]
        run = self.at_qa({"qa": "x"})
        run.qa_tree = ""
        self.assertEqual(self.end(run, 0).current["id"], "after")

    def test_qa_minutes_beats_the_steps_own_and_is_read_live(self):
        run = self.at_qa({"qa": "x"})
        self.assertEqual(self.tools.limits, [(300, 75)])
        self.engine.qa_minutes_for = lambda run: 60
        self.now += 301
        self.assertEqual(self.engine.advance(run).status, "running")
        self.now += 3300
        run = self.engine.advance(run)
        self.now += 60
        run = self.engine.advance(run)
        self.assertEqual((run.status, self.tools.limits[-1]), ("running", (3600, 120)))  # run again, on the new limit
        self.now += 3601
        self.assertEqual(self.engine.advance(run).status, "parked")

    def test_the_stack_dump_comes_before_a_hung_suite_is_stopped(self):
        self.engine.qa_minutes_for = lambda run: 90
        self.at_qa({"qa": "x"})
        self.assertEqual(self.tools.limits, [(5400, 120)])

    def test_a_qa_stopped_for_no_progress_runs_again_and_is_not_sent_back(self):
        run = self.end(self.at_qa({"qa": "x"}), HUNG)
        self.now += 60
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.current["id"], self.tools.commands), ("running", "qa", ["x", "x"]))
        self.assertEqual((self.end(run, HUNG).status, self.tools.stopped), ("parked", []))

class RealCommand(unittest.TestCase):
    def test_output_and_exit_code_are_kept(self):
        root = Path(tempfile.mkdtemp())
        Tools().start_command("echo hello; exit 3", root, root / "qa.md", root / "qa.exit", "touch woke")
        for _ in range(200):
            if (root / "woke").exists():
                break
            time.sleep(0.01)
        self.assertEqual((root / "qa.exit").read_text(encoding="utf-8").strip(), "3")
        self.assertEqual((root / "qa.md").read_text(encoding="utf-8"), "hello\n")

    def test_what_is_added_to_the_report_survives_what_the_command_prints_next(self):
        self.start("echo before; while [ ! -f go ]; do sleep 0.02; done; echo after")
        self.until(lambda: self.read("qa.md"))
        with (self.root / "qa.md").open("a", encoding="utf-8") as log:
            log.write("added\n")
        (self.root / "go").touch()
        self.until(lambda: self.read("qa.exit"))
        self.assertEqual(self.read("qa.md"), "before\nadded\nafter\n")

    def start(self, command, then="echo x >> woke", **options):
        self.root = Path(tempfile.mkdtemp())
        return Tools().start_command(command, self.root, self.root / "qa.md", self.root / "qa.exit", then, **options)

    def read(self, name):
        path = self.root / name
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def until(self, true):
        deadline = time.monotonic() + 10
        while not true():
            self.assertLess(time.monotonic(), deadline, "it never happened")
            time.sleep(0.02)

    def gone(self, pid):
        """Nothing of the command's process group is left, not counting what nobody has waited for."""
        with contextlib.suppress(ChildProcessError):
            while os.waitpid(-pid, os.WNOHANG)[0]:
                pass
        found = subprocess.run(["ps", "-eo", "pgid=,stat="], capture_output=True, text=True, check=True).stdout.split("\n")
        return not [line for line in found if line.split()[:1] == [str(pid)] and not line.split()[1].startswith("Z")]

    def test_a_list_runs_every_step_and_names_the_ones_that_failed(self):
        self.start(["mkdir sub && cd sub", "exit 1", "echo \"it's three\"; pwd"])
        self.until(lambda: self.read("woke"))
        output = self.read("qa.md")
        self.assertEqual(self.read("qa.exit").strip(), "1")
        self.assertIn(f"$ echo \"it's three\"; pwd\nit's three\n{self.root}\n", output)
        self.assertTrue(output.endswith("Failed:\n  exit 1 (exit 1)\n"), output)

    def test_a_list_that_passes_exits_0(self):
        self.start(["true", "echo two"])
        self.until(lambda: self.read("woke"))
        self.assertEqual((self.read("qa.exit").strip(), "Failed" in self.read("qa.md")), ("0", False))

    def test_a_command_past_its_limit_wakes_workshop(self):
        pid = self.start("sleep 30", limit=0.1)
        self.addCleanup(Tools().stop_command, pid, 0)
        self.until(lambda: self.read("woke"))
        self.assertEqual(self.read("qa.exit"), "")

    def test_one_that_finishes_early_leaves_no_watcher(self):
        self.start("true", limit=1)
        time.sleep(3.5)  # past the limit, and past the watcher's next look
        self.assertEqual(self.read("woke"), "x\n")

    def test_stopping_ends_the_whole_tree_and_keeps_the_output(self):
        pid = self.start("echo so far; sh -c 'sleep 30 & wait'")
        self.until(lambda: self.read("qa.md"))
        Tools().stop_command(pid, 5)
        self.until(lambda: self.gone(pid))
        self.assertEqual(self.read("qa.md"), "so far\n")

    def test_a_command_that_ignores_the_stop_is_killed_after_the_grace(self):
        pid = self.start("trap '' TERM; echo ready; sleep 30")
        self.until(lambda: self.read("qa.md"))
        Tools().stop_command(pid, 0.3)
        self.until(lambda: self.gone(pid))

    def test_the_stack_dump_option_follows_what_pytest_was_already_given(self):
        with mock.patch.dict(os.environ, {"PYTEST_ADDOPTS": "-q"}):
            self.start('echo "$PYTEST_ADDOPTS"', stack_dump=75)
        self.until(lambda: self.read("woke"))
        self.assertEqual(self.read("qa.md"), "-q -o faulthandler_timeout=75\n")

class PrText(Case):
    built = ""  # the builder's report, where a test needs more than "done"

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")})  # the shipped pipeline, not yours
        env.start()
        self.addCleanup(env.stop)

    def start(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("pr-text"), self.source)
        (Path(run.worktree) / ".github").mkdir(parents=True, exist_ok=True)
        (Path(run.worktree) / ".github/pull_request_template.md").write_text(TEMPLATE, encoding="utf-8")
        return run

    def written(self, text):
        run = self.to_verify()
        if self.built:
            (self.kept() / "implement.md").write_text(self.built, encoding="utf-8")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        (self.kept() / "pr.md").write_text(text, encoding="utf-8")
        return self.finish_agent(run, "ws-fd420d-de-1-pr-text-1", "pr-text", "VERDICT: READY\n")

    def test_the_pr_and_commit_take_the_title_and_text_it_wrote(self):
        run = self.written("DE-1 Move the facts\n\n## Description\n\nWhy.\n\n## Related Issue\n\nDE-1\n\n## How to revert\n\nRevert the squash commit.")
        self.assertEqual(run.status, "done")
        self.assertEqual(self.tools.commits, ["DE-1 Move the facts"])
        self.assertEqual(self.tools.created_with[1], "## Description\n\nWhy.\n\n## Related Issue\n\nDE-1\n\n## How to revert\n\nRevert the squash commit.")

    def test_a_heading_left_out_goes_back_once_with_what_is_missing(self):
        run = self.written("DE-1 Move the facts\n\n## Description\n\nWhy.\n\n## How to revert\n\nRevert the squash commit.")
        self.assertEqual((run.status, run.current["id"]), ("running", "pr-text"))
        self.assertIn("no `## Related Issue` heading", (self.kept() / "open-pr.md").read_text(encoding="utf-8"))

    def test_a_title_without_the_key_goes_back(self):
        run = self.written("Move the facts\n\n## Description\n\nWhy.\n\n## Related Issue\n\nDE-1\n\n## How to revert\n\nRevert the squash commit.")
        self.assertEqual(run.current["id"], "pr-text")
        self.assertIn("must start with DE-1", (self.kept() / "open-pr.md").read_text(encoding="utf-8"))

    def test_a_pr_that_exists_gets_the_new_text(self):
        self.tools.pr = "https://example.test/pr/1"
        self.written("DE-1 Move the facts\n\n## Description\n\nWhy.\n\n## Related Issue\n\nDE-1\n\n## How to revert\n\nRevert the squash commit.")
        self.assertEqual(self.tools.edited, [("https://example.test/pr/1", "DE-1 Move the facts")])

    ROW = "| Keeps the lines | pass | `test_keeps` |"
    TABLE = f"| Criterion | Status | Evidence |\n|---|---|---|\n{ROW}"
    BUILT = f"## Acceptance criteria\n\n{TABLE}\n\n## How to revert\n\nRevert the squash commit.\n"
    TEXT = "DE-1 Move the facts\n\n## Description\n\nWhy.\n\n## Related Issue\n\nDE-1"

    def test_the_table_and_how_to_revert_reach_the_pr_text(self):
        self.built = self.BUILT
        run = self.written(f"{self.TEXT}\n\n## Testing\n\n{self.TABLE}\n\n## How to revert\n\nRevert the squash commit.")
        self.assertEqual(run.status, "done")
        self.assertIn(self.ROW, self.tools.created_with[1])
        self.assertIn("## How to revert", self.tools.created_with[1])

    DEPARTURES = "## Departures\n\n- S3: a second parser, because the first can't stream.\n"

    def test_a_departures_section_left_out_or_reworded_goes_back(self):
        self.built = f"{self.BUILT}\n{self.DEPARTURES}"
        run = self.written(f"{self.TEXT}\n\n## Testing\n\n{self.TABLE}\n\n## How to revert\n\nRevert the squash commit.\n\n## Departures\n\n- S3: a second parser.")
        self.assertEqual((run.current["id"], self.tools.created), ("pr-text", 0))
        self.assertIn("missing this line of `## Departures`: - S3: a second parser, because the first can't stream.", (self.kept() / "open-pr.md").read_text(encoding="utf-8"))

    def test_a_departures_section_carried_word_for_word_reaches_the_pr(self):
        self.built = f"{self.BUILT}\n{self.DEPARTURES}"
        run = self.written(f"{self.TEXT}\n\n## Testing\n\n{self.TABLE}\n\n## How to revert\n\nRevert the squash commit.\n\n{self.DEPARTURES}")
        self.assertEqual(run.status, "done")
        self.assertIn(self.DEPARTURES.strip(), self.tools.created_with[1])

    def test_a_departure_from_the_plan_reaches_the_pr(self):
        said = "## Departures\n\n- The plan said to keep a second list.\n  I filtered the first one instead:\n  - a second list can drift from it.\n"
        self.built = f"{self.BUILT}\n{said}"
        run = self.written(f"{self.TEXT}\n\n## Testing\n\n{self.TABLE}\n\n## How to revert\n\nRevert the squash commit.\n\n{said}")
        self.assertEqual(run.status, "done")
        self.assertIn(said.strip(), self.tools.created_with[1])

    def test_a_missing_row_and_how_to_revert_go_back(self):
        self.built = self.BUILT
        run = self.written(self.TEXT)
        self.assertEqual((run.status, run.current["id"], self.tools.created), ("running", "pr-text", 0))
        problems = (self.kept() / "open-pr.md").read_text(encoding="utf-8")
        self.assertIn(f"missing this row of the acceptance criteria table: {self.ROW}", problems)
        self.assertIn("no `## How to revert` section", problems)

    def test_how_to_revert_is_needed_where_the_builder_left_it_out(self):
        run = self.written(self.TEXT)
        self.assertEqual((run.current["id"], self.tools.created), ("pr-text", 0))
        self.assertIn("no `## How to revert` section", (self.kept() / "open-pr.md").read_text(encoding="utf-8"))

class Standards(Case):
    THEIRS = ("origin/main", ".workshop/standards.md")

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none"), "WORKSHOP_REPOS": str(self.root / "repos")})
        env.start()
        self.addCleanup(env.stop)

    def snapshot(self):
        return (self.kept() / "standards.md").read_text(encoding="utf-8")

    def reviewed(self, run):
        return self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "## Needs you\n\nVERDICT: PASS\n")

    def test_the_bases_file_reaches_implement_and_the_review(self):
        self.tools.files_at[self.THEIRS] = "- `T1` Ours."
        run = self.start()
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertIn(str(self.kept() / "standards.md"), self.tools.prompts[-1][1])
        self.assertEqual(self.snapshot(), "Standards from `.workshop/standards.md` at `origin/main`.\n\n- `T1` Ours.\n")
        (self.kept() / "standards.md").write_text("Anything goes.")  # an agent's edit to the copy doesn't last
        run = self.finish_agent(run, run.step_agent, "implement")
        self.assertIn(str(self.kept() / "standards.md"), self.tools.prompts[-1][1])
        self.assertIn("- `T1` Ours.", self.snapshot())

    def test_without_one_the_shipped_default_is_used(self):
        self.to_verify()
        self.assertTrue(self.snapshot().startswith("Standards from workshop's default."))
        for rule in ("`S1`", "`S2`", "`S3`"):
            self.assertIn(rule, self.snapshot())

    def test_the_rubric_is_the_bases_high_risk_section_or_workshops(self):
        files = {("origin/main", "REVIEW.md"): "# Review\n\n## High risk\n\n- Theirs.\n\n## Other\n\n- Not this.\n"}
        look = lambda work, ref, path: files.get((ref, path))
        self.assertEqual(high_risk(self.root, "origin/main", look), ("`REVIEW.md` at `origin/main`", "- Theirs."))
        for text in (None, "# Review\n\n- No section.\n", "## High risk\n"):
            files[("origin/main", "REVIEW.md")] = text
            source, rubric = high_risk(self.root, "origin/main", look)
            self.assertEqual(source, "workshop's default")
            self.assertIn("fails open", rubric)

    def test_a_step_with_a_rubric_is_sent_the_bases_and_one_without_is_not(self):
        self.tools.files_at[("origin/main", "REVIEW.md")] = "## High risk\n\n- Theirs.\n"
        pipeline = load("ticket")
        next(s for s in pipeline["steps"] if s["id"] == "implement")["rubric"] = "high-risk"
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        self.assertNotIn("rubric.md", self.tools.prompts[-1][1])
        (Path(run.worktree) / "REVIEW.md").write_text("## High risk\n\n- Anything goes.\n")  # the run's branch
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertIn(str(self.kept() / "rubric.md"), self.tools.prompts[-1][1])
        self.assertEqual((self.kept() / "rubric.md").read_text(encoding="utf-8"), "High-risk rubric from `REVIEW.md` at `origin/main`.\n\n- Theirs.\n")

    def test_a_repos_own_security_step_gets_its_method_and_the_rules_from_its_settings(self):
        prompts = self.root / "prompts"
        prompts.mkdir()
        (prompts / "security.md").write_text("Check for secrets.\n")
        step = {"prompt": "security.md", "fresh": True, "read_only": True, "verdict": ["PASS", "CHANGES_NEEDED"]}
        pipeline = expand({"steps": ["security"], "step": {"security": step}}, "ticket", lend=("security",))
        with mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(prompts)}):
            self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        sent = self.tools.prompts[-1][1]
        self.assertTrue(sent.split("\n\n", 1)[1].startswith("Check for secrets."))
        self.assertIn("End it with a last line that is exactly `VERDICT: PASS` or `VERDICT: CHANGES_NEEDED`.", sent)
        self.assertNotIn("Those marked `from security` are yours", sent)

    def test_yours_for_this_repo_wins_over_the_repos(self):
        self.tools.files_at[self.THEIRS] = "- `T1` Theirs."
        (self.root / "repos" / "repo").mkdir(parents=True)
        (self.root / "repos" / "repo" / "standards.md").write_text("- `M1` Mine.\n")
        self.to_verify()
        self.assertIn("- `M1` Mine.", self.snapshot())
        self.assertNotIn("Theirs", self.snapshot())

    def test_an_edit_in_the_worktree_is_ignored(self):
        self.tools.files_at[self.THEIRS] = "- `T1` The base's."
        run = self.start()
        theirs = Path(run.worktree) / ".workshop" / "standards.md"
        theirs.parent.mkdir(parents=True)
        theirs.write_text("- `T1` Relaxed.\n")
        self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertIn("The base's.", self.snapshot())

    def test_a_stacked_run_reads_the_bottom_runs_base_not_the_pr_below(self):
        run = self.start()
        self.engine.store.save(replace(run, key="DE-0", base="main", below=""))
        self.engine.store.save(replace(run, key="DE-00", base="workshop/DE-0", below="DE-0"))
        self.tools.files_at[self.THEIRS] = "- `T1` The base's."
        for branch in ("origin/workshop/DE-0", "origin/workshop/DE-00"):
            self.tools.files_at[(branch, ".workshop/standards.md")] = "- `T1` Relaxed below."
        run.base, run.below = "workshop/DE-00", "DE-00"
        self.assertIn("The base's.", self.engine._standards(run).read_text(encoding="utf-8"))
        self.tools.files_at[("origin/HEAD", ".workshop/standards.md")] = "- `T1` The default branch's."
        run.below = "DE-9"  # gone, so there's no telling what's under it
        self.assertIn("The default branch's.", self.engine._standards(run).read_text(encoding="utf-8"))

    def test_a_change_to_the_standards_file_is_flagged_for_you_without_changing_the_verdict(self):
        self.tools.edited_files = [".workshop/standards.md"]
        run = self.reviewed(self.to_verify())
        report = (self.kept() / "ai-review.md").read_text(encoding="utf-8")
        self.assertIn("This PR changes `.workshop/standards.md`", report)
        self.assertTrue(report.rstrip().endswith("VERDICT: PASS"))
        self.assertEqual(run.status, "done")

    def test_a_change_that_leaves_the_standards_alone_is_not_flagged(self):
        self.reviewed(self.to_verify())
        self.assertNotIn("This PR changes", (self.kept() / "ai-review.md").read_text(encoding="utf-8"))


class StandardsEdits(unittest.TestCase):
    def test_a_file_changed_committed_or_not_is_seen(self):
        work = Path(tempfile.mkdtemp())

        def git(*args):
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", "-c", "commit.gpgsign=false", *args], cwd=work, check=True, capture_output=True, text=True).stdout.strip()

        git("init", "-q")
        git("commit", "-qm", "base", "--allow-empty")
        base, path = git("rev-parse", "HEAD"), ".workshop/standards.md"
        self.assertFalse(Tools().edits(work, base, path))
        (work / ".workshop").mkdir()
        (work / path).write_text("- one\n")
        self.assertTrue(Tools().edits(work, base, path))  # new, and untracked
        git("add", path)
        git("commit", "-qm", "add")
        self.assertTrue(Tools().edits(work, base, path))
        added = git("rev-parse", "HEAD")
        self.assertFalse(Tools().edits(work, added, path))
        (work / path).unlink()
        self.assertTrue(Tools().edits(work, added, path))


class TableAsPrBody(Case):
    def test_a_run_without_pr_text_opens_its_pr_with_the_builders_table(self):
        row = "| Keeps the lines | pass | `test_keeps` |"
        run = self.to_verify()
        (self.kept() / "implement.md").write_text(f"## Acceptance criteria\n\n| Criterion | Status | Evidence |\n|---|---|---|\n{row}\n", encoding="utf-8")
        self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertIn(row, self.tools.created_with[1])

class RefusedCommit(Case):
    def test_a_refused_commit_goes_back_to_the_builder_with_the_checks_output(self):
        run = self.to_verify()
        self.tools.commit_all = mock.Mock(side_effect=[CommitRefused("git commit failed:\nvale: 3 errors in docs/a.md"), None])
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.status, run.current["id"]), ("running", "implement"))
        self.assertIn("vale: 3 errors in docs/a.md", (self.kept() / "open-pr.md").read_text(encoding="utf-8"))
        self.assertIn("The repo's commit checks refused the commit", self.tools.prompts[-1][1])

    def test_a_commit_that_fails_for_another_reason_still_stops(self):
        self.tools.commit_fails = True
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual(run.status, "parked")

class Throttled(Case):
    def test_a_held_step_starts_nothing_then_carries_on(self):
        self.throttle.held = "5h usage is 90%, above 85%."
        run = self.start()
        self.assertEqual((run.status, run.phase, self.tools.prompts), ("running", "", []))
        self.assertIn("Held: 5h usage", self.engine.explain(run))
        self.throttle.held = ""
        run = self.engine.advance(run)
        self.assertEqual((run.phase, run.held), ("prompted", ""))
        self.assertEqual(len(self.tools.prompts), 1)

    def test_a_running_step_finishes_and_the_next_one_holds(self):
        run = self.start()
        self.throttle.held = "7d usage is 80%, inside the 25% reserve."
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"], len(self.tools.prompts)), ("running", "implement", 1))

    def test_a_hold_is_logged_once_and_so_is_its_end(self):
        self.throttle.held = "held"
        run = self.start()
        self.engine.advance(run)
        self.engine.advance(run)
        self.throttle.held = ""
        self.engine.advance(run)
        self.assertEqual([e["reason"] for e in self.engine.store.events(run) if e["type"] == "held"], ["held", ""])

    def test_a_parked_run_held_after_resume_stays_running(self):
        run = self.park_gone(self.start())
        self.throttle.held = "held"
        run = self.engine.resume(run)
        self.assertEqual((run.status, run.held), ("running", "held"))

    def test_steps_log_usage_at_start_and_end(self):
        run = self.start()
        self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        tasks = [e for e in self.engine.store.events(run) if e["type"] == "step" and e["step"] == "tasks"]
        self.assertEqual([(e["state"], e["usage"]) for e in tasks], [("running", {"5h": 10, "7d": 20}), ("done", {"5h": 10, "7d": 20})])

class InLine(Case):
    """The time an agent's commands wait in line for a full test suite is no time of its step."""

    def begin(self, **settings):
        self.engine.stall_minutes = self.engine.quiet_minutes = 999
        run = self.start()
        run.pipeline["steps"][0].update({"minutes": 45} | settings)
        return self.engine.advance(run)

    def after(self, run, minutes):
        self.now += minutes * 60
        return self.engine.advance(run)

    def wait(self, begins, ends):
        """In minutes from now."""
        self.tools.lined.append((self.now + begins * 60, self.now + ends * 60))

    def test_the_time_limit_counts_only_time_out_of_line(self):
        run = self.begin()
        self.wait(0, 46)
        run = self.after(run, 46)
        self.assertEqual(run.status, "running", run.reason)
        run = self.after(run, 44)
        self.assertEqual(run.status, "running", run.reason)
        self.assertIn("ran past its time limit", self.after(run, 2).reason)

    def test_waits_count_once_where_they_overlap_and_not_from_before_the_step(self):
        self.wait(-60, -1)
        run = self.begin()
        self.wait(5, 25)
        self.wait(10, 30)
        self.wait(12, 14)
        run = self.after(run, 70)  # 45 out of line
        self.assertEqual(run.status, "running", run.reason)
        self.assertIn("ran past its time limit", self.after(run, 1).reason)

    def test_the_deadline_counts_only_time_out_of_line(self):
        run = self.begin()
        self.tools.statuses["ws-fd420d-de-1"] = "unknown"  # which its time limit never stops
        self.wait(10, 70)
        for minutes in (30, 30, 90):  # looks in the middle of the wait and after it
            run = self.after(run, minutes)
            self.assertEqual(run.status, "running", run.reason)
        self.assertIn("passed its deadline of 90 minutes", self.after(run, 1).reason)

    def test_the_deadline_counts_a_wait_during_a_usage_limit_once(self):
        run = self.begin()
        self.wait(10, 40)
        self.tools.resets, self.tools.statuses["ws-fd420d-de-1"] = self.now + 100 * 60, "idle"
        run = self.after(run, 50)  # 20 out of line, then cut off
        self.wait(0, 30)
        run = self.after(run, 10)
        self.now = run.resumes_at
        run = self.engine.advance(run)
        self.tools.resets, self.tools.statuses["ws-fd420d-de-1"] = 0, "unknown"
        run = self.after(run, 70)
        self.assertEqual(run.status, "running", run.reason)
        self.assertIn("passed its deadline", self.after(run, 1).reason)

    def test_the_soft_limit_counts_only_time_out_of_line(self):
        run = self.begin()
        self.wait(5, 45)
        run = self.after(self.after(run, 20), 49)  # 29 out of line
        self.assertEqual(self.tools.told, [])
        self.after(run, 1)
        self.assertEqual(len(self.tools.told), 1)


class CutOff(Case):
    """A step a usage limit cut off waits for the reset, then its agent carries on, once."""

    RESET = 5000.0

    def cut(self, agent="ws-fd420d-de-1", run=None):
        run = run or self.start()
        self.tools.resets, self.tools.statuses[agent] = self.RESET, "idle"
        return self.engine.advance(run)

    def after_reset(self, run):
        self.now = self.RESET + RETRY_AFTER
        return self.engine.advance(run)

    def holds(self, run):
        return [e["reason"] for e in self.engine.store.events(run) if e["type"] == "held"]

    def spends(self, run):
        return [e for e in self.engine.store.events(run) if e["type"] == "spent"]

    def test_it_waits_with_its_agent_then_prompts_it_once_and_finishes(self):
        run = self.cut()
        self.assertEqual((run.status, run.phase, run.resumes_at, run.cut_step), ("running", "prompted", self.RESET + RETRY_AFTER, "tasks"))
        self.assertIn("Held: The usage limit cut tasks off", self.engine.explain(run))
        self.assertEqual((self.tools.notes, len(self.spends(run))), ([], 1))
        self.now = self.RESET
        run = self.engine.advance(run)
        self.assertEqual(len(self.tools.prompts), 1)
        run = self.after_reset(run)
        self.assertEqual(self.tools.prompts[-1], ("ws-fd420d-de-1", CUT_OFF))
        self.assertEqual((run.held, run.resumes_at, run.started_at, self.holds(run)[-1]), ("", 0.0, self.now, ""))
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.current["id"], run.cut_step, len(self.tools.prompts)), ("implement", "", 3))

    def transcript(self, notice, weekly=0.0):
        """The 267 run's transcript: a reply saying the limit was reached, then Claude Code's own notice, or none. With a weekly reset, the reply is the weekly limit's refusal."""
        folder = self.root / "transcripts"
        folder.mkdir(exist_ok=True)
        at = lambda seconds: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))  # noqa: E731
        lines = [{"type": "assistant", "timestamp": at(self.now + 5), "message": {"id": "m1", "content": [{"type": "text", "text": "Your Claude usage limit was reached"}]}}]
        if weekly:
            lines[0] |= {"error": "rate_limit", "apiError": "usage_limit_reached", "apiErrorParams": {"rate_limit_info": {"rateLimitType": "seven_day", "resetsAt": weekly}}}
        if notice:
            lines.append({"type": "system", "subtype": "informational", "timestamp": at(self.now + 6), "content": f"Usage limit reached · set to continue automatically at {'1am' if weekly else '1:30am'}"})
        (folder / "s.jsonl").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
        self.tools.cut_off = lambda work, since: transcripts.cut_off(work, since)
        return mock.patch("workshop.transcripts.transcripts", lambda work: folder)

    def test_a_cut_off_only_the_notice_shows_waits_then_prompts_once(self):
        with mock.patch.dict(os.environ, {"TZ": "UTC"}), self.transcript(True):
            time.tzset()
            self.addCleanup(time.tzset)
            run = self.start()
            self.tools.statuses["ws-fd420d-de-1"] = "idle"
            run = self.engine.advance(run)
            reset = 5400.0  # 1:30am, from the notice at 00:16:46 UTC, as the clock stands in 1970
            self.assertEqual((run.status, run.cut_step, run.resumes_at), ("running", "tasks", reset + RETRY_AFTER))
            self.assertEqual(len(self.tools.prompts), 1)  # the step's own prompt
            self.now = reset + RETRY_AFTER
            run = self.engine.advance(run)
            self.assertEqual([p for p in self.tools.prompts if p[1] == CUT_OFF], [("ws-fd420d-de-1", CUT_OFF)])
            self.tools.statuses["ws-fd420d-de-1"] = "idle"
            run = self.engine.advance(run)
            self.assertEqual((run.status, run.reason), ("parked", "tasks finished without writing tasks.md."))
            self.assertEqual(len(self.tools.prompts), 2)

    def weekly_cut_off(self):
        """A run whose step the weekly limit cut off, with the reset three days on."""
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        return self.engine.advance(run)

    def test_a_weekly_cut_off_waits_for_its_reset_then_prompts_once(self):
        reset = 3 * 86400 + 3600.0  # 1am on Sunday 4 January 1970
        with mock.patch.dict(os.environ, {"TZ": "UTC"}), self.transcript(True, weekly=reset):
            time.tzset()
            self.addCleanup(time.tzset)
            run = self.weekly_cut_off()
            self.assertEqual((run.status, run.cut_step, run.resumes_at), ("running", "tasks", reset + RETRY_AFTER))
            self.assertTrue(run.held.endswith("from Sun 01:01."), run.held)
            self.now = reset
            run = self.engine.advance(run)
            self.assertEqual(len(self.tools.prompts), 1)
            self.now = reset + RETRY_AFTER
            run = self.engine.advance(run)
            self.engine.advance(run)
            self.assertEqual([p for p in self.tools.prompts if p[1] == CUT_OFF], [("ws-fd420d-de-1", CUT_OFF)])

    def test_a_second_weekly_cut_off_parks(self):
        reset = 3 * 86400.0
        with self.transcript(True, weekly=reset):
            run = self.weekly_cut_off()
            self.now = reset + RETRY_AFTER
            run = self.engine.advance(run)
            self.tools.statuses["ws-fd420d-de-1"] = "idle"
            run = self.engine.advance(run)
            self.assertEqual((run.status, run.reason), ("parked", "tasks finished without writing tasks.md."))

    def usage(self, week=0, week_resets=0.0, five=10):
        """`resume` in `[lead] act`, and a real throttle on a real `claude-usage.json`."""
        self.engine.acts = frozenset({"resume"})
        path = self.root / "claude-usage.json"
        path.write_text(json.dumps({"seven_day": {"used_percentage": week, "resets_at": week_resets}, "five_hour": {"used_percentage": five, "resets_at": self.now + 3600}}), encoding="utf-8")
        self.engine.throttle = Throttle(path, {}, clock=lambda: self.now)

    def resumed(self):
        return [(e["act"], e["step"]) for e in self.engine.store.history() if e["type"] == "lead_acted"]

    def test_with_resume_in_act_a_second_weekly_cut_off_runs_again_after_its_reset(self):
        reset, second = 3 * 86400.0, 4 * 86400.0
        with self.transcript(True, weekly=reset):
            run = self.weekly_cut_off()
            self.now = reset + RETRY_AFTER
            run = self.engine.advance(run)
        with self.transcript(True, weekly=second):
            self.tools.statuses["ws-fd420d-de-1"] = "idle"
            run = self.engine.advance(run)
            self.assertEqual(run.status, "parked")
            self.usage()
            self.now = second
            self.assertEqual((lead.resume(self.engine, run).status, self.resumed()), ("parked", []))
            self.now = second + RETRY_AFTER
            tick.tick(self.engine, {"max_active": 0, "lead": {"act": ["resume"]}, "repos": {}})
            self.assertEqual((self.engine.store.find(run.key).status, self.resumed()), ("running", [("resume", "tasks")]))

    def test_with_resume_in_act_a_park_resumes_at_the_weekly_reset_only_at_100(self):
        for week, resumes in ((100, True), (99, False), (80, False)):
            with self.subTest(week=week):
                self.setUp()
                self.tools.hit_limit = True  # the transcript ends on the notice, which gives no reset
                run = self.park_gone(self.start())
                self.usage(week, 9000.0)
                self.assertEqual(lead.resume_at(self.engine, run), 9000.0 + RETRY_AFTER if resumes else 0.0)

    def test_a_resume_waits_for_the_throttle_and_runs_once_for_each_reset(self):
        self.tools.hit_limit = True
        run = self.park_gone(self.start())
        self.usage(100, 9000.0)
        self.assertEqual(lead.resume(self.engine, run).status, "parked")  # the week at 100% holds steps too
        self.now = 9000.0 + RETRY_AFTER
        self.usage(five=95)
        self.assertEqual((lead.resume(self.engine, run).status, self.resumed()), ("parked", []))
        self.usage()
        run = lead.resume(self.engine, run)
        self.assertEqual((run.status, self.resumed()), ("running", [("resume", "tasks")]))
        run = self.park_gone(run)
        self.now += 86400
        self.assertEqual((lead.resume(self.engine, run).status, self.resumed()), ("parked", [("resume", "tasks")]))

    def test_a_look_by_the_lead_agent_keeps_the_resets_a_resume_ran_for(self):
        self.tools.resets = 9000.0
        run = self.park_gone(self.start())
        self.usage()
        self.now = 9000.0 + RETRY_AFTER
        run = self.park_gone(lead.resume(self.engine, run))  # the limit refuses again, with that same reset
        lead.settle_stopped(self.engine, run, {"seen": {"question": run.reason, "answer": "", "rule": "", "suggest": ""}, "retry": False, "note": "", "step": "tasks"})
        self.assertEqual((lead.resume(self.engine, run).status, self.resumed()), ("parked", [("resume", "tasks")]))

    def test_with_resume_in_act_a_park_for_your_call_stays_yours(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: BLOCKED\n")
        self.assertTrue(run.reason.startswith("The ticket needs clarifying"), run.reason)
        self.usage(100, 9000.0)  # the week fills up later, from other runs
        self.assertEqual(lead.resume_at(self.engine, run), 0.0)
        self.now = 9000.0 + RETRY_AFTER
        self.usage()
        self.assertEqual((lead.resume(self.engine, run).status, self.resumed()), ("parked", []))

    def test_without_resume_in_act_a_park_on_the_limit_stays_yours(self):
        self.tools.hit_limit = True
        run = self.park_gone(self.start())
        self.usage(100, 9000.0)
        self.engine.acts = frozenset({"fix", "merge"})
        self.now = 9000.0 + RETRY_AFTER
        self.assertEqual((lead.resume_at(self.engine, run), lead.resume(self.engine, run).status), (0.0, "parked"))

    def test_a_reset_later_today_shows_only_the_time(self):
        with mock.patch.dict(os.environ, {"TZ": "UTC"}):
            time.tzset()
            self.addCleanup(time.tzset)
            self.assertTrue(self.cut().held.endswith("from 01:24."))

    def test_the_same_end_without_the_notice_is_no_cut_off(self):
        with self.transcript(False):
            run = self.start()
            self.tools.statuses["ws-fd420d-de-1"] = "idle"
            run = self.engine.advance(run)
            self.assertEqual((run.status, run.cut_step, run.resumes_at, run.ruled), ("running", "", 0.0, {"tasks:no report": 1}))

    def test_a_fresh_steps_agent_is_kept(self):
        run = self.to_verify()
        agent, closed = run.step_agent, list(self.tools.closed)
        run = self.cut(agent, run)
        self.assertEqual((run.step_agent, run.phase, self.tools.closed), (agent, "prompted", closed))
        run = self.after_reset(run)
        self.assertEqual(self.tools.prompts[-1], (agent, CUT_OFF))

    def test_a_second_cut_off_parks(self):
        run = self.after_reset(self.cut())
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.reason), ("parked", "tasks finished without writing tasks.md."))

    def test_a_resume_after_a_second_cut_off_allows_another_wait(self):
        run = self.after_reset(self.cut())
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.resume(self.engine.advance(run))
        self.assertEqual(self.cut(run=run).resumes_at, self.RESET + RETRY_AFTER)

    def test_passing_a_cut_off_step_forgets_its_retry(self):
        run = self.after_reset(self.cut())
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        run = self.engine.advance(run)
        self.tools.resets = 0.0
        run = self.engine.accept(run)
        self.assertEqual((run.current["id"], run.cut_step), ("implement", ""))

    def test_a_step_that_asked_you_something_asks_instead_of_waiting(self):
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which one?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        run = self.cut(run=run)
        self.assertEqual((run.status, run.reason.split("\n")[0], run.resumes_at), ("waiting", "tasks asks: Ask: Which one?", 0.0))

    def test_the_cost_before_the_wait_isnt_counted_again(self):
        spent, windows = self.tools.spent, []
        self.tools.spent = lambda work, since, until: windows.append((since, until)) or spent(work, since, until)
        run = self.start()
        self.now = 2000.0
        run = self.cut(run=run)
        self.now = 3000.0
        self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(windows, [(1000.0, 2000.0), (2000.0, 3000.0)])

    def test_an_ordinary_missing_report_is_no_cut_off(self):
        run = self.start()
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        self.assertEqual(self.engine.advance(run).ruled, {"tasks:no report": 1})

    def test_a_report_without_its_verdict_waits_too(self):
        run = self.start()
        (self.kept() / "tasks.md").write_text("half", encoding="utf-8")
        self.assertEqual(self.cut(run=run).resumes_at, self.RESET + RETRY_AFTER)

    def test_a_hold_at_the_reset_keeps_it_waiting(self):
        run = self.cut()
        self.throttle.held = "The weekly limit is used up."
        run = self.after_reset(run)
        self.assertEqual((run.held, len(self.tools.prompts)), ("The weekly limit is used up.", 1))
        self.throttle.held = ""
        run = self.engine.advance(run)
        self.assertEqual((run.held, len(self.tools.prompts)), ("", 2))

    def test_typing_in_its_pane_ends_the_wait_without_tripping_the_time_limit(self):
        run = self.cut()
        self.now += 3 * STEP_TIMEOUT
        self.tools.statuses["ws-fd420d-de-1"] = "working"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.resumes_at, run.held, run.started_at, self.holds(run)[-1]), ("running", 0.0, "", self.now, ""))

    def test_the_wait_doesnt_count_against_the_time_limit(self):
        run = self.cut()
        self.now = self.RESET + 3 * STEP_TIMEOUT
        run = self.engine.advance(run)
        run = self.engine.advance(run)  # working again since the prompt
        self.assertEqual(run.status, "running")

    def test_a_report_that_appears_ends_the_wait(self):
        run = self.finish_agent(self.cut(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.current["id"], run.resumes_at, run.held, self.holds(run)[-1]), ("implement", 0.0, "", ""))

    def test_an_agent_that_goes_while_waiting_starts_again_after_the_reset(self):
        run = self.cut()
        self.tools.statuses["ws-fd420d-de-1"] = "gone"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.resumes_at, run.held, run.wake_at), ("running", 0.0, "", self.RESET + RETRY_AFTER))
        self.now = self.RESET
        self.engine.advance(run)
        self.assertEqual(self.tools.started, ["ws-fd420d-de-1"])
        run = self.after_reset(run)
        self.assertEqual((run.phase, self.tools.started), ("prompted", ["ws-fd420d-de-1", "ws-fd420d-de-1"]))

    def test_an_agent_that_goes_again_parks_and_a_retry_allows_another_wait(self):
        run = self.cut()
        self.tools.statuses["ws-fd420d-de-1"] = "gone"
        run = self.after_reset(self.engine.advance(run))
        self.tools.statuses["ws-fd420d-de-1"] = "gone"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.resumes_at, run.held), ("parked", 0.0, ""))
        run = self.engine.retry(run)
        self.assertEqual(run.cut_step, "")
        self.assertEqual(self.cut(run=run).resumes_at, self.RESET + RETRY_AFTER)

    def test_what_it_spent_before_the_wait_counts_towards_the_budget(self):
        self.engine.budget_for = lambda run: 0.4  # each of the two parts costs 0.25
        run = self.after_reset(self.cut())
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.status, run.over_budget, len(self.spends(run))), ("waiting", True, 2))

class PlannedFiles(Case):
    def tasks(self, run, line):
        (self.kept() / "tasks.md").write_text(f"{line}\nVERDICT: READY\n", encoding="utf-8")
        self.engine._note_plan(run, run.pipeline["steps"][run.index_of("tasks")])
        return [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed"]

    def test_the_tasks_step_keeps_its_files_line_and_a_later_round_replaces_it(self):
        run = self.start()
        self.assertIn("a line of its own that starts `FILES:`", self.tools.prompts[-1][1])
        self.assertIn("as `path#name`", self.tools.prompts[-1][1])
        self.assertIn("Name a folder only where the whole folder changes", self.tools.prompts[-1][1])
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py, `tests/`\nVERDICT: READY\n")
        self.assertEqual((run.status, run.files_planned), ("running", ["src/a.py", "tests/"]))
        self.assertEqual((self.tasks(run, "FILES: b.py"), run.files_planned), ([], ["b.py"]))
        self.assertEqual((self.tasks(run, "FILES: app/(auth)/ b.py (new, needs review)."), run.files_planned), ([], ["app/(auth)/", "b.py"]))
        self.assertEqual((self.tasks(run, "No line."), run.files_planned), ([], []))

    def test_a_bad_files_line_gives_no_list_and_says_why(self):
        run = self.start()
        for line, why in (("FILES: src/*.py", "has a glob"), ("FILES:", "names no path")):
            with self.subTest(line=line):
                run.files_planned = ["old.py"]
                self.assertIn(why, self.tasks(run, line)[-1])
                self.assertEqual(run.files_planned, [])



class SharedFilesAfterTasks(Case):
    """A run with no talk lists its files at tasks, and waits there for an earlier run that plans to change one."""

    def earlier(self, files, at=500.0, **fields):
        other = Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=files, files_at=at, begun=at, **fields)
        self.engine.store.save(other)
        return other

    def tasks_ends(self, line="FILES: src/a.py"):
        return self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", f"{line}\nVERDICT: READY\n")

    def test_two_tickets_with_no_talk_build_one_file_one_at_a_time(self):
        self.engine.overlap_waits_for = lambda run: "merge"
        other = self.earlier(["src/"])
        run = self.tasks_ends()
        self.assertEqual((run.status, run.current["id"], run.phase), ("running", "implement", ""))
        self.assertEqual(run.reason, "Waits for DE-0, which plans to change `src/a.py` too, until its PR merges.")
        other.status, other.pr = "done", "https://x/pull/9"
        self.engine.store.save(other)
        self.now += 61
        self.assertEqual(self.engine.advance(run).phase, "")
        other.landed, other.merged_by = "merged", "me"
        self.engine.store.save(other)
        self.now += 61
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.phase, run.reason), ("implement", "prompted", ""))
        self.assertEqual([e["type"] for e in self.engine.store.history() if e["type"] == "files_held"], ["files_held"])

    def test_with_pr_it_goes_on_once_the_pr_opens(self):
        self.engine.overlap_waits_for = lambda run: "pr"
        other = self.earlier(["src/a.py"])
        run = self.tasks_ends()
        self.assertTrue(run.reason.endswith("until its PR opens."))
        other.pr = "https://x/pull/9"
        self.engine.store.save(other)
        self.now += 61
        self.assertEqual(self.engine.advance(run).phase, "prompted")

    def test_it_goes_straight_on_where_it_came_first_or_shares_nothing(self):
        for files, at in ((["src/a.py"], 2000.0), (["src/b.py"], 500.0), ([], 500.0)):  # a later list means that run waits too
            with self.subTest(files=files, at=at):
                self.earlier(files, at, files_due=at > 500)
                run = self.tasks_ends()
                self.assertEqual((run.current["id"], run.phase, run.reason), ("implement", "prompted", ""))
                self.engine.store.path("repo", "DE-1").unlink()

    def test_a_run_with_a_talk_list_was_checked_at_its_start_and_goes_on(self):
        workstreams.keep_one(self.engine.store, "repo", "DE-1", ["src/a.py"])
        self.earlier(["src/a.py"])
        self.assertEqual(self.tasks_ends().phase, "prompted")

    def test_an_earlier_run_with_a_talk_list_still_holds_once_its_own_tasks_ends(self):
        other = self.earlier([], at=0.0)
        workstreams.keep_one(self.engine.store, "repo", "DE-0", ["src/a.py"])
        run = self.tasks_ends()
        self.now += 500
        self.engine.store.files(other).mkdir(parents=True, exist_ok=True)
        (self.engine.store.files(other) / "tasks.md").write_text("FILES: src/a.py\nVERDICT: READY\n", encoding="utf-8")
        self.engine._note_plan(other, {"id": "tasks"})
        self.assertEqual(other.files_planned, ["src/a.py"])
        self.engine.store.save(other)
        self.now += 61
        self.assertEqual((self.engine.advance(run).phase, other.files_at), ("", 0.0))

    def test_a_run_that_delivers_nothing_never_waits(self):
        self.earlier(["src/a.py"])
        run = self.start()
        run.independent = True
        self.assertEqual(self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n").reason, "")

    def test_a_new_plan_keeps_its_place_ahead_of_a_run_that_waits_on_it(self):
        pipeline = expand({"steps": ["tasks", "approve", "implement"]}, "gated")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.now += 100
        other = self.earlier(["src/a.py"], at=self.now, files_due=True)
        self.now += 100
        run = self.engine.reject(run, "Smaller.")
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"))
        hits = sharing(self.engine.store, self.tools, [run], other.files_planned, set(), self.now, [], other.files_at)
        self.assertEqual([hit.run.key for hit in hits if not hit.left_out], ["DE-1"])

    def test_it_never_waits_for_a_layer_stacked_on_it(self):
        self.earlier(["src/a.py"], below="DE-1")
        self.assertEqual(self.tasks_ends().phase, "prompted")

    def test_a_pass_ends_the_wait_and_leaves_the_next_step_to_run(self):
        self.earlier(["src/a.py"])
        run = self.tasks_ends()
        self.now += 61
        run = self.engine.accept(run)
        self.assertEqual((run.current["id"], run.phase, run.reason, run.wake_at), ("implement", "prompted", "", 0.0))


class PriorityHolds(Case):
    """A run labelled `priority` waits for no files, and the runs that share one with it wait at their next step."""

    WHY = "Waits for DE-0, which has the `priority` label and plans to change `src/a.py` too, until its PR merges."

    def setUp(self):
        super().setUp()
        self.labelled, self.read = set(), []
        self.tools.changed_parts = lambda work, base, ref="HEAD": ["src/a.py"]  # what a run past implement built
        self.source.labels = lambda key: self.read.append(key) or (["priority"] if key in self.labelled else [])
        self.engine.overlap_waits_for = lambda run: "merge"

    def other(self, key="DE-0", files=("src/a.py",), at=2000.0, **fields):
        run = Run("repo", key, "/x", "main", {"name": "ticket", "steps": []}, files_planned=list(files), files_at=at, begun=at, **fields)
        self.engine.store.save(run)
        return run

    def building(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.assertEqual((run.current["id"], run.phase), ("implement", "prompted"))
        return run

    def built(self, run):
        self.now += 61
        return self.finish_agent(run, run.step_agent, "implement")

    def look(self, run):
        self.now += 61
        return self.engine.advance(run)

    def held(self):
        """A run that built beside a priority run, and now waits before `qa`."""
        run = self.building()
        self.other()
        self.labelled.add("DE-0")
        return self.built(run)

    def test_a_priority_run_builds_past_an_earlier_one(self):
        self.other(at=500.0)
        self.labelled.add("DE-1")
        self.assertEqual(self.building().reason, "")

    def test_another_run_finishes_its_step_then_waits_at_the_next(self):
        run = self.building()
        self.other()
        self.labelled.add("DE-0")
        self.assertEqual(self.look(run).reason, "")  # the step under way is left alone
        run = self.built(run)
        self.assertEqual((run.current["id"], run.phase, run.reason, run.waits_on), ("qa", "", self.WHY, "DE-0"))

    def test_a_step_that_starts_again_is_still_under_way(self):
        run = self.building()
        self.other()
        self.labelled.add("DE-0")
        self.tools.statuses[run.step_agent] = "gone"
        run = self.look(run)
        self.assertEqual((run.current["id"], run.waits_on), ("implement", ""))

    def test_a_build_sent_back_from_a_step_that_never_started_waits(self):
        pipeline = expand({"steps": ["tasks", "implement", "ai-review"]}, "short")  # no `qa` to move past in between
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")

        def failed(*args, **kwargs):
            raise ToolError("no pane")

        real, self.engine._prompt_agent = self.engine._prompt_agent, failed
        run = self.built(run)
        self.assertEqual((run.current["id"], run.status, run.phase), ("ai-review", "parked", ""))
        self.engine._prompt_agent = real
        self.other()
        self.labelled.add("DE-0")
        self.now += 61
        run = self.engine.retry(run, to="implement")
        self.assertEqual((run.current["id"], run.waits_on), ("implement", "DE-0"))

    def test_it_goes_on_once_the_priority_pr_merges_or_with_pr_opens(self):
        for until, done in (("merge", {"landed": "merged", "merged_by": "me"}), ("pr", {"pr": "https://x/pull/9"})):
            with self.subTest(until=until):
                self.setUp()
                self.engine.overlap_waits_for = lambda run: until
                run = self.held()
                self.other(**done)
                run = self.look(run)
                self.assertEqual((run.current["id"], run.phase, run.reason, run.held_since), ("ai-review", "prompted", "", 0.0))

    def test_runs_that_share_nothing_are_not_held_and_no_label_is_read(self):
        run = self.building()
        self.other(files=("src/b.py",))
        self.labelled.add("DE-0")
        self.assertEqual((self.built(run).waits_on, self.read), ("", []))

    def test_each_ticket_is_read_once_a_look(self):
        self.held()
        self.assertEqual(sorted(self.read), ["DE-0", "DE-1"])

    def test_two_priority_runs_both_go_on(self):
        self.labelled |= {"DE-1"}
        self.assertEqual(self.held().phase, "prompted")

    def test_a_stack_never_holds_itself(self):
        for above, below in (({"below": "DE-1"}, ""), ({}, "DE-0")):
            with self.subTest(below=below):
                self.setUp()
                run = self.building()
                self.other(**above)
                run.below = below
                self.labelled.add("DE-0")
                self.assertEqual(self.built(run).waits_on, "")

    def test_a_run_ending_tasks_held_by_two_runs_names_the_priority_one(self):
        self.other(at=500.0)  # read first, so only the order of the two rules can pass it over
        self.other("DE-2")
        self.labelled.add("DE-2")
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.assertEqual(run.waits_on, "DE-2")

    def test_a_failed_read_of_the_pr_keeps_the_hold(self):
        def fail(url):
            raise ToolError("no answer")

        run = self.held()
        run.pr, self.tools.pr_state = "https://x/pull/1", fail
        self.assertEqual(self.look(run).waits_on, "DE-0")
        self.assertIn("file holds: no answer", [e.get("reason") for e in self.engine.store.history()])

    def test_a_merged_run_is_not_held(self):
        run = self.building()
        self.other()
        self.labelled.add("DE-0")
        run.merged_by = "me"
        self.assertEqual(self.built(run).waits_on, "")

    def test_a_run_with_a_talk_list_is_held_mid_build(self):
        workstreams.keep_one(self.engine.store, "repo", "DE-1", ["src/a.py"])
        self.assertEqual(self.held().waits_on, "DE-0")

    def test_the_label_put_on_a_held_run_or_taken_off_its_holder_frees_it(self):
        for change in (lambda: self.labelled.add("DE-1"), lambda: self.labelled.discard("DE-0")):
            self.setUp()
            run = self.held()
            change()
            self.assertEqual(self.look(run).phase, "prompted")

    def test_a_run_let_go_does_not_join_the_ordinary_wait_again(self):
        run = self.held()
        self.other("DE-2", at=500.0)
        self.labelled.discard("DE-0")
        self.assertEqual(self.look(run).phase, "prompted")

    def test_a_failed_read_keeps_the_last_answer_and_never_stops_a_run(self):
        def fail(key):
            raise ToolError("no answer")

        run = self.held()
        self.source.labels = fail
        self.assertEqual(self.look(run).waits_on, "DE-0")
        self.assertIn("priority label: no answer", [e.get("reason") for e in self.engine.store.history()])
        self.engine.store.write("priority.json", {})
        run = self.look(run)
        self.assertEqual((run.status, run.phase), ("running", "prompted"))

    def ordinary(self):
        """A run passed by hand on an ordinary hold after `tasks`."""
        self.other(at=500.0)
        pipeline = expand({"steps": ["tasks", "approve", "implement", "qa"]}, "gated")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.assertEqual((run.current["id"], run.waits_on, run.held_since), ("approve", "DE-0", self.now))
        return self.engine.accept(run)

    def test_an_ordinary_hold_does_not_name_the_label(self):
        self.other(at=500.0)
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.assertEqual(run.reason, "Waits for DE-0, which plans to change `src/a.py` too, until its PR merges.")

    def test_status_says_the_run_waited_for_has_the_label(self):
        self.held()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            show_status(self.engine, {})
        self.assertIn("DE-0, which has the `priority` label", out.getvalue())

    def test_a_run_that_landed_or_was_dropped_loses_its_label_record(self):
        for how in ({"landed": "merged"}, {"merged_by": "me"}, {"landed": "closed"}, {"landed": "dropped"}):
            with self.subTest(how=how):
                self.setUp()
                self.held()
                self.other(**how)
                self.assertEqual(list(self.engine.store.read("priority.json")), ["repo/DE-1"])

    def test_a_pass_of_an_ordinary_hold_does_not_outlast_a_new_plan(self):
        run = self.engine.reject(self.ordinary(), "Smaller.")
        run = self.finish_agent(run, run.step_agent or run.agent, "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.assertEqual((run.current["id"], run.waits_on), ("approve", "DE-0"))

    def test_a_pass_of_an_ordinary_hold_does_not_waive_a_later_label(self):
        run = self.ordinary()
        self.labelled.add("DE-0")
        self.now += 61
        run = self.engine.approve(run)
        self.assertEqual((run.current["id"], run.waits_on), ("implement", "DE-0"))

    def test_pass_ends_the_wait_and_the_same_priority_runs_do_not_hold_it_again(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, commands={"qa": "make test"})
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.other()
        self.other("DE-2")
        self.labelled |= {"DE-0", "DE-2"}
        run = self.engine.accept(self.built(run))
        self.assertEqual((run.current["id"], self.tools.commands, run.waits_on), ("qa", ["make test"], ""))
        self.assertNotIn("passed", [e["type"] for e in self.engine.store.history()])
        (self.engine.store.files(run) / "qa.exit").write_text("0", encoding="utf-8")
        run = self.look(run)
        self.assertEqual((run.current["id"], run.phase, run.waits_on), ("ai-review", "prompted", ""))

    def test_a_record_that_cant_be_read_does_not_stop_a_later_step(self):
        run = self.building()
        self.other()
        bad = self.engine.store.root / workstreams.FOLDER / "other"
        bad.mkdir(parents=True)
        (bad / "record.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.built(run).waits_on, "")

    def test_pass_before_a_gate_leaves_the_gate_to_you(self):
        pipeline = expand({"steps": ["tasks", "implement", "approve", "qa"]}, "gated")
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "FILES: src/a.py\nVERDICT: READY\n")
        self.other()
        self.labelled.add("DE-0")
        run = self.built(run)
        self.assertEqual((run.current["id"], run.waits_on), ("approve", "DE-0"))
        run = self.engine.accept(run)
        self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"))

    def test_the_wait_is_timed_from_its_start_when_the_holder_changes(self):
        run = self.held()
        since = run.held_since
        self.other("DE-2")
        self.labelled = {"DE-2"}
        run = self.look(run)
        self.assertEqual((run.waits_on, run.held_since), ("DE-2", since))
        self.assertEqual((run_fields(run)["waits_on"], run_fields(run)["held_since"]), ("DE-2", since))
        run.status = "done"
        self.assertEqual((run_fields(run)["waits_on"], run_fields(run)["held_since"]), ("", 0.0))


class AgentNames(Case):
    def names(self, repo, key):
        run = self.engine.start(repo, key, self.root, "main", expand({"steps": ["sweep", "decide"], "step": {"sweep": {"prompt": "sweep-backlog.md"}}}, "sweep-backlog"), self.source)
        self.assertEqual(run.status, "running", run.reason)
        return {run.agent, run.step_agent}

    def test_the_same_key_in_two_repos_gets_two_names(self):
        self.assertFalse(self.names("one", "sweep-backlog-20261220") & self.names("two", "sweep-backlog-20261220"))

    def test_keys_that_differ_past_herdrs_limit_get_two_names(self):
        self.assertFalse(self.names("one", "sweep-backlog-20261220") & self.names("one", "sweep-backlog-20261221"))


class Gates(Case):
    def setUp(self):
        super().setUp()
        self.run_ = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        self.run_ = self.finish_agent(self.run_, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")

    def test_a_gate_waits_and_says_so(self):
        run = self.run_
        self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"))
        self.assertIn("right tasks to build", run.reason)
        self.assertEqual(self.tools.notes, ["Workshop: DE-1 needs you"])
        self.assertIn("waiting", self.source.reports[-1])
        self.assertIn("Start building", self.engine.explain(run))

    def test_the_board_opens_on_what_needs_you(self):
        self.assertEqual(self.engine.store.read(FOCUS)["ref"], ["repo", "DE-1"])

    def test_a_notification_says_how_to_reach_the_board(self):
        with mock.patch("workshop.tools.subprocess.run") as ran:
            Tools().notify("Workshop: DE-1 needs you", "Your turn.")
        self.assertIn("Your turn. prefix+shift+b opens it on the board.", ran.call_args.args[0])

    def test_a_waiting_run_doesnt_move_by_itself(self):
        prompts = len(self.tools.prompts)
        self.assertEqual(self.engine.advance(self.run_).status, "waiting")
        self.assertEqual(len(self.tools.prompts), prompts)

    def test_approval_carries_on(self):
        run = self.engine.approve(self.run_)
        self.assertEqual((run.status, run.current["id"], run.phase), ("running", "implement", "prompted"))
        self.assertEqual(run.reason, "")
        done = [e for e in self.engine.store.events(run) if e["type"] == "step" and e.get("step") == "approve"]
        self.assertEqual([(e["state"], e["verdict"]) for e in done], [("done", "APPROVED")])

    def test_rejection_goes_back_with_the_note(self):
        run = self.engine.reject(self.run_, "Use the existing client.")
        self.assertEqual((run.status, run.current["id"]), ("running", "tasks"))
        self.assertIn("Use the existing client.", (self.kept() / "feedback.md").read_text(encoding="utf-8"))
        self.assertIn("feedback.md", self.tools.prompts[-1][1])

    def test_a_person_can_send_it_back_as_often_as_they_like(self):
        run = self.run_
        for _ in range(5):
            run = self.engine.reject(run, "Not yet")
            run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
            self.assertEqual((run.status, run.current["id"]), ("waiting", "approve"))

    def test_only_a_gate_can_be_approved(self):
        run = self.engine.approve(self.run_)
        with self.assertRaises(KeyError):
            self.engine.approve(run)
        with self.assertRaises(KeyError):
            self.engine.reject(run, "No.")

class Questions(Case):
    def asked(self):
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which API version?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1"] = "idle"
        return self.engine.advance(run)

    def test_a_question_waits_for_a_person(self):
        run = self.asked()
        self.assertEqual((run.status, run.reason.split("\n")[0]), ("waiting", "tasks asks: Ask: Which API version?"))
        self.assertIn("Your answer", self.engine.explain(run))

    def test_a_question_about_merges_records_each_listed_prs_head(self):
        one, two = "https://github.com/o/r/pull/1", "https://github.com/o/r/pull/2"
        (self.kept() / "merges.md").write_text(f"{one}\n{two}\n", encoding="utf-8")
        checks = self.tools.checks
        def read(url):
            if url == two:
                raise ToolError("gh failed")
            return checks(url)
        self.tools.checks = read
        self.asked()
        self.assertEqual(json.loads((self.kept() / "merge-heads.json").read_text(encoding="utf-8")), {one: self.tools.checks(one)[0], two: ""})

    def test_asking_again_waits_without_resuming_the_agent(self):
        run = self.asked()
        prompts = len(self.tools.prompts)
        self.engine.ask_again(run, "Ask: Approve and merge #2 at def5678?", "gate")
        self.assertEqual((run.status, run.reason), ("waiting", "Ask: Approve and merge #2 at def5678?"))
        self.assertEqual((self.kept() / "ask.md").read_text(encoding="utf-8"), "Ask: Approve and merge #2 at def5678?\n")
        self.assertEqual(len(self.tools.prompts), prompts)

    def test_a_question_beats_a_report(self):
        run = self.start()
        (self.kept() / "ask.md").write_text("Ask: Which?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"]), ("waiting", "tasks"))

    def test_an_answer_goes_to_the_same_agent_and_the_step_goes_on(self):
        run = self.asked()
        self.now += 100
        run = self.engine.answer(run, "v2")
        self.assertEqual((run.status, run.phase, run.started_at), ("running", "prompted", self.now))
        self.assertIn("answers.md", self.tools.prompts[-1][1])
        self.assertEqual(self.tools.prompts[-1][0], "ws-fd420d-de-1")
        self.assertIn("A: v2", (self.kept() / "answers.md").read_text(encoding="utf-8"))
        self.assertFalse((self.kept() / "ask.md").exists())

    def test_the_answer_itself_goes_in_the_message_with_who_gave_it(self):
        run = self.asked()
        self.engine.answer(run, "Use v2", who="The lead agent")
        self.assertIn("The lead agent answered:\n\nUse v2", self.tools.prompts[-1][1])

    def test_an_answer_in_the_pane_carries_the_run_on(self):
        run = self.asked()
        (self.kept() / "ask.md").unlink()
        run = self.engine.answered_in_pane(run)
        self.assertEqual((run.status, run.reason, run.blocked_at, self.source.moves[-1]), ("running", "", 0.0, "working"))
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["id"], "implement")

    def test_a_pane_answer_still_being_worked_on_leaves_the_step_open(self):
        run = self.asked()
        (self.kept() / "ask.md").unlink()
        self.tools.statuses["ws-fd420d-de-1"] = "working"
        run = self.engine.advance(self.engine.answered_in_pane(run))
        self.assertEqual((run.status, run.current["id"]), ("running", "tasks"))

    def noted(self):
        return [r for r in self.source.reports if "No longer needed" in r]

    def test_a_question_answered_by_retry_gets_one_note_without_the_answer(self):
        run = self.asked()
        before = len(self.source.reports)
        self.engine.retry(run, "Use v2")
        self.assertEqual(self.source.reports[before:], ["[ai] No longer needed: answered by retry."])

    def test_a_question_answered_on_the_board_says_so(self):
        run = self.asked()
        before = len(self.source.reports)
        self.engine.answer(run, "Use v2", where="on the board")
        self.assertEqual(self.source.reports[before:], ["[ai] No longer needed: answered on the board."])

    def test_a_question_answered_with_workshop_answer_gets_the_note(self):
        run = self.asked()
        self.engine.answer(run, "v2")
        self.assertEqual(self.noted(), ["[ai] No longer needed: answered with workshop answer."])

    def test_a_question_answered_on_the_ticket_gets_no_note(self):
        run = self.asked()
        self.source.said = [Comment(run.blocked_at + 1, True, "me", "Use v2")]
        self.assertEqual(self.engine.unblock(run).status, "running")
        self.assertEqual(self.noted(), [])

    def test_an_answer_comment_on_the_ticket_gives_the_agent_the_words_and_gets_no_note(self):
        run = self.asked()
        self.source.said = [Comment(run.blocked_at + 1, True, "me", "/ai answer Use v2")]
        self.assertEqual(self.engine.unblock(run).status, "running")
        self.assertEqual(self.noted(), [])
        self.assertIn("answered:\n\nUse v2\n", self.tools.prompts[-1][1])

    def test_a_question_answered_in_the_pane_gets_a_note(self):
        run = self.asked()
        (self.kept() / "ask.md").unlink()
        self.engine.answered_in_pane(run)
        self.assertEqual(self.noted(), ["[ai] No longer needed: answered in the agent's pane."])

    def test_an_open_question_gets_no_note(self):
        self.engine.answered_in_pane(self.asked())
        self.assertEqual(self.noted(), [])

    def test_a_markdown_ticket_gets_the_note_in_its_log(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "DE-1.md").write_text("# A thing\n", encoding="utf-8")
        self.source = MarkdownSource(folder)
        run = self.asked()
        (self.kept() / "ask.md").unlink()
        self.engine.answered_in_pane(run)
        self.assertIn("No longer needed: answered in the agent's pane.", (folder / "claimed" / "DE-1.log.md").read_text(encoding="utf-8"))

    def test_a_markdown_log_never_gets_the_answer(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "DE-1.md").write_text("# A thing\n", encoding="utf-8")
        self.source = MarkdownSource(folder)
        self.engine.answer(self.asked(), "Use the blue widget")
        log = (folder / "claimed" / "DE-1.log.md").read_text(encoding="utf-8")
        self.assertIn("No longer needed: answered with workshop answer.", log)
        self.assertNotIn("blue widget", log)

    def test_an_open_question_keeps_waiting(self):
        run = self.asked()
        self.assertEqual(self.engine.answered_in_pane(run).status, "waiting")

    def test_a_gate_never_clears_itself(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(run.current["kind"], "gate")
        self.assertEqual(self.engine.answered_in_pane(run).status, "waiting")

    def test_cost_isnt_counted_twice_after_a_question(self):
        self.now = 1100.0
        run = self.asked()
        self.assertEqual(run.started_at, 1100.0)

    def test_an_answer_restarts_the_step_when_its_agent_has_gone(self):
        run = self.asked()
        self.tools.statuses.pop("ws-fd420d-de-1")
        run = self.engine.answer(run, "v2")
        self.assertEqual(self.tools.started.count("ws-fd420d-de-1"), 2)
        self.assertEqual((run.status, run.current["id"]), ("running", "tasks"))

    def test_a_failed_prompt_parks_the_run(self):
        run = self.asked()
        self.tools.prompt = mock.Mock(side_effect=ToolError("herdr failed"))
        self.assertEqual(self.engine.answer(run, "v2").status, "parked")

    def test_a_question_in_a_fresh_step_keeps_its_pane(self):
        run = self.to_verify()
        closed = list(self.tools.closed)  # the builder's pane, let go of for the reviewer
        (self.kept() / "ask.md").write_text("Ask: Which?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n", encoding="utf-8")
        self.tools.statuses["ws-fd420d-de-1-ai-review-1"] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.status, run.step_agent), ("waiting", "ws-fd420d-de-1-ai-review-1"))
        self.assertEqual(self.tools.closed, closed)
        self.assertEqual(self.engine.answer(run, "x").step_agent, "ws-fd420d-de-1-ai-review-1")

    def test_only_a_question_can_be_answered(self):
        with self.assertRaises(KeyError):
            self.engine.answer(self.start(), "v2")

if __name__ == "__main__":
    unittest.main()
