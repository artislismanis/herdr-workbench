"""`workshop note` steers a run at work, or ends its step: features/note.md."""

import isolation  # noqa: F401
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_asks  # noqa: E402
from fakes import HOOKS  # noqa: E402
from test_engine_proof_hidden import STEPS, Hidden  # noqa: E402
from workshop import answers, hidden, lead  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.engine_base import REVIEW_CALL  # noqa: E402
from workshop.features import note  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.stopcards import ACCEPTS_HOOKS, KEEPS_SECRET, cards  # noqa: E402
from workshop.store import run_from  # noqa: E402
from workshop.tick import advance_all  # noqa: E402

SAID = "Use the old parser."
NEW = "A locked account gets a 423."
PASS = "## Findings\n\nVERDICT: PASS\n"
BLOCKS = "## Findings\n\n### F1 blocking: A fault\n\nIn a.py:3.\n\nVERDICT: CHANGES_NEEDED\n"
PLAIN = [step for step in STEPS if step != "acceptance-tests"]


class Noted(Hidden):
    def leave(self, *flags, text=SAID):
        self.out = note.note(self.engine, ["note", "DE-1", text, *(flags or ["--no-done-line"])])
        return self.load()

    def load(self):
        return self.engine.store.load("repo", "DE-1")

    def tick(self, times=1):
        for _ in range(times):
            self.now += 60
            advance_all(self.engine)
        return self.load()

    def finish(self, text):
        run = self.load()
        return self.finish_agent(run, run.step_agent or run.agent, run.current["id"], text)

    def prompt(self, step):
        return max(self.kept().glob(f"prompt-{step}-*.md"), key=lambda path: int(path.stem.rpartition("-")[2])).read_text(encoding="utf-8")

    def times(self):
        return sum(text.count(SAID) for _, text in self.tools.told)

    def at(self):
        run = self.load()
        return run.status, run.current["id"]


class Delivery(Noted):
    def test_a_working_builder_gets_it_once_at_once(self):
        self.to_implement(PLAIN)
        self.assertFalse(self.leave().unread_note)
        self.assertEqual((self.times(), self.at()), (1, ("running", "implement")))
        self.tick(2)
        self.assertEqual(self.times(), 1)
        self.build(self.load())
        self.finish(BLOCKS)
        self.assertEqual(self.at(), ("running", "implement"))
        self.assertNotIn(SAID, self.prompt("implement"))

    def test_one_left_in_a_review_waits_for_the_next_build_prompt(self):
        self.build(self.to_implement(PLAIN))
        self.assertTrue(self.leave().unread_note)
        self.assertEqual((self.times(), self.at()), (0, ("running", "ai-review")))
        self.assertFalse(self.finish(BLOCKS).unread_note)
        self.assertEqual((self.prompt("implement").count(SAID), self.times()), (1, 0))
        self.assertIn("win over the review findings where the two differ", self.prompt("implement"))
        self.build(self.load())
        self.assertIn(SAID, self.prompt("ai-review"))

    def test_reviews_that_pass_with_one_unread_send_it_to_the_builder_and_use_no_round(self):
        self.tools.tree = "same"  # so only the note makes a review that passed read again
        self.build(self.to_implement([*PLAIN, "security", "pr-text"]))
        self.leave()
        self.finish(PASS)
        self.assertIn(SAID, self.prompt("security"))
        run = self.finish(PASS)
        self.assertEqual((self.at(), run.unread_note, run.loops.get("ai-review", 0)), (("running", "implement"), False, 0))
        self.assertIn(SAID, self.prompt("implement"))
        self.build(self.load())
        self.assertEqual(self.at(), ("running", "ai-review"))

    def test_one_the_agent_could_not_get_goes_at_the_next_look(self):
        run = self.to_implement(PLAIN)
        self.tools.statuses[run.step_agent] = "blocked"
        self.assertTrue(self.leave().unread_note)
        self.tools.statuses[run.step_agent], self.tools.prompt_fails = "working", "no herdr"
        self.assertTrue(self.tick().unread_note)
        self.tools.prompt_fails = ""
        self.assertFalse(self.tick().unread_note)
        self.assertEqual(self.times(), 1)

    def test_a_builder_that_finishes_first_is_sent_back_to_it(self):
        run = self.to_implement(PLAIN)
        self.tools.statuses[run.step_agent] = "idle"
        (self.kept() / "implement.md").write_text("done", encoding="utf-8")
        self.leave()
        self.assertEqual((self.at(), self.tools.prompts[-1][1].count(SAID)), (("running", "implement"), 1))
        self.assertFalse(self.load().unread_note)

    def test_the_planner_hears_it_and_the_builder_reads_it_too(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", self.to_implement(PLAIN).pipeline, self.source, restart=True)
        self.assertTrue(self.leave().unread_note)
        self.tick()
        self.assertEqual((self.times(), self.at()), (1, ("running", "tasks")))
        self.finish_agent(self.load(), run.agent, "tasks", "Bug: no\nVERDICT: READY\n")
        self.assertIn(SAID, self.prompt("implement"))

    def test_a_restart_keeps_one_no_builder_has_read(self):
        self.build(self.to_implement(PLAIN))
        run = self.leave()
        run = self.engine.start("repo", "DE-1", self.root, "main", run.pipeline, self.source, restart=True)
        self.assertTrue(self.load().unread_note)
        self.finish_agent(self.load(), run.agent, "tasks", "Bug: no\nVERDICT: READY\n")
        self.assertEqual((self.prompt("implement").count(SAID), self.load().unread_note), (1, False))

    def test_a_builder_told_only_to_diagnose_starts_again_with_the_fix(self):
        run = self.to_implement(PLAIN)
        run.diagnosis, run.premise_round = {"implement": "asked"}, ["", ""]
        self.engine.save(run)
        self.assertEqual((self.leave().diagnosis, self.prompt("implement").count(SAID)), ({}, 1))
        self.assertIn(run.step_pane, self.tools.closed)

    def test_the_text_stays_off_the_ticket_and_out_of_the_log(self):
        self.to_implement()
        self.leave("--stop", "--done-line", "1", NEW)
        kept = json.dumps([self.source.reports, self.source.sent, self.engine.store.history()], default=str)
        self.assertFalse(SAID in kept or NEW in kept)

    def test_a_stopped_run_keeps_it_and_stays_stopped(self):
        run = self.to_implement(PLAIN)
        self.engine._park(run, "It broke.", "broken")
        self.engine.save(run)
        run = self.leave("--stop", "--no-done-line")
        self.assertEqual((run.status, run.reason, run.hold_reason, run.unread_note), ("parked", "It broke.", "", True))

    def test_a_line_the_lead_changes_on_a_stopped_run_never_reads_as_a_stop_of_yours(self):
        run = self.to_implement()
        self.engine._park(run, "It broke.", "broken")
        self.engine.save(run)
        note.note(self.engine, ["note", "DE-1", SAID, "--done-line", "1", NEW], note.LEAD)
        run = self.load()
        self.assertTrue(run.reason.startswith("It broke.\n\nThe Lead changed its plan at implement with a note."), run.reason)
        self.assertEqual((run.status, run.hold_reason), ("parked", note.LEAD_HOLD))
        self.assertNotIn("You stopped it", run.reason)
        self.assertFalse(self.engine.store.events(run)[-1].get("yours"))


class Stop(Noted):
    def stays(self, step, way):
        run = self.load()
        before = len(self.tools.started), len(self.tools.prompts), len(self.tools.commands), len(self.tools.asked)
        self.assertEqual((self.at(), run.phase, run.command_pid), (("parked", step), "", 0))
        self.assertIn(way, run.reason)
        self.assertTrue(lead.set_aside(self.engine, run))
        self.tick(3)
        self.assertEqual((self.at(), before), (("parked", step), (len(self.tools.started), len(self.tools.prompts), len(self.tools.commands), len(self.tools.asked))))

    def test_it_ends_the_builder_and_keeps_its_edits(self):
        run = self.to_implement(PLAIN)
        self.tools.work.mkdir(exist_ok=True)
        (self.tools.work / "half.py").write_text("x", encoding="utf-8")
        spent = lambda: [e["step"] for e in self.engine.store.history() if e["type"] == "spent"]  # noqa: E731
        before = spent()
        self.leave("--stop", "--no-done-line")
        self.assertIn(run.step_pane, self.tools.closed)
        self.assertEqual(spent(), [*before, "implement"])
        self.stays("implement", "workshop retry")
        self.assertTrue((self.tools.work / "half.py").exists())
        self.engine.retry(self.load(), "Go on.")
        self.assertIn("A: Go on.", self.file("answers.md"))
        self.assertEqual((self.at(), self.prompt("implement").count(SAID)), (("running", "implement"), 1))

    def test_a_builder_stopped_in_a_fix_still_gets_the_findings(self):
        self.build(self.to_implement(PLAIN))
        self.finish(BLOCKS)
        self.leave("--stop", "--no-done-line")
        self.engine.retry(self.load(), "Go on.")
        self.assertIn("ai-review.md", self.prompt("implement"))
        self.assertIn(SAID, self.prompt("implement"))

    def test_it_ends_the_command_at_qa(self):
        self.build(self.to_implement(["tasks", "implement", "qa", "ai-review"], commands={"qa": "make test"}))
        self.leave("--stop", "--no-done-line")
        self.assertEqual(self.tools.stopped, [4242])
        self.stays("qa", "workshop retry")
        self.engine.retry(self.load())
        self.assertEqual(self.at(), ("running", "qa"))

    def test_it_puts_the_files_back_at_proof(self):
        self.to_proof()
        self.assertTrue(self.copy().exists())
        self.leave("--stop", "--no-done-line")
        self.assertEqual((self.tools.stopped, self.copy().exists(), self.load().hidden_laid), ([4242], False, []))
        self.stays("proof", "workshop retry")

    def test_a_stop_at_proof_names_the_lines_a_pass_waives(self):
        self.ran(self.to_proof(), "hidden-0", 1)
        self.leave("--stop", "--no-done-line")
        self.stays("proof", "Done line 1, 'A locked account is refused.'")
        self.assertEqual(len(self.engine.accept(self.load()).passed_lines), 1)

    def test_with_a_changed_line_it_stops_before_the_tests_are_written(self):
        self.to_implement()
        self.leave("--stop", "--done-line", "1", NEW)
        self.stays("acceptance-tests", "workshop retry")
        self.assertIn(NEW, self.file("tasks.md"))


class DoneLines(Noted):
    def test_it_asks_which_line_changes_and_does_nothing(self):
        run = self.to_implement()
        with self.assertRaises(ToolError) as asked:
            note.note(self.engine, ["note", "DE-1", SAID])
        for said in ("1. A locked account is refused.", "3. The message reads well.", "--no-done-line", "--done-line <n>"):
            self.assertIn(said, str(asked.exception))
        self.assertEqual((self.load(), self.tools.told), (run, []))

    def test_a_changed_line_has_its_tests_written_before_the_build_goes_on(self):
        run = self.to_implement()
        self.leave("--done-line", "2", NEW)
        self.assertEqual(self.at(), ("running", "acceptance-tests"))
        self.assertIn(run.step_pane, self.tools.closed)
        self.assertEqual(hidden.done_lines(self.file("tasks.md")), ["A locked account is refused.", NEW, "The message reads well."])
        self.assertNotIn("feedback.md", self.prompt("acceptance-tests"))
        self.assertEqual(self.times(), 0)
        self.write_tests([{"line": n, "reason": "By eye."} for n in (1, 2, 3)])
        self.finish("VERDICT: READY\n")
        self.assertEqual(self.at(), ("running", "implement"))
        self.assertTrue(SAID in self.prompt("implement") and NEW in self.prompt("implement"))

    def test_the_answers_log_never_takes_the_cut_short_text_as_a_question(self):
        for flags in ((), ("--stop",)):
            for stopped in ("", "It broke."):
                with self.subTest(flags=flags, stopped=stopped):
                    self.setUp()
                    run = self.to_implement()
                    if stopped:
                        self.engine._park(run, stopped, "broken")
                        self.engine.save(run)
                    self.leave(*flags, "--done-line", "1", NEW)
                    self.assertEqual(answers.entries(self.engine.store)[-1]["question"], stopped)

    def test_with_no_tests_to_write_the_builder_hears_the_new_line_at_once(self):
        self.to_implement(PLAIN)
        self.leave("--done-line", "1", NEW)
        self.assertEqual((self.at(), self.times()), (("running", "implement"), 1))
        self.assertIn(NEW, self.file("tasks.md"))

    def warned(self, warning, risk):
        """A changed line moves the stopped run, twice over, and the warning stays first on its card."""
        before = self.load().reason
        self.assertIn(warning, before)
        (self.kept() / "acceptance-tests.md").write_text("VERDICT: READY\n", encoding="utf-8")  # the fake's own holds a card, which would show instead
        for line in ("1", "2"):
            run = self.leave("--done-line", line, NEW)
            self.assertEqual(self.at(), ("parked", "acceptance-tests"))
            self.assertTrue(run.reason.startswith(f"{before}\n\nYou stopped it at "), run.reason)
            self.assertEqual(run.reason.count("You stopped it at "), 1)
            [card] = cards(self.engine, run)
            self.assertIn(warning, card.question)
            self.assertIn(risk, card.options[0][0])

    def test_a_stop_for_changed_hooks_keeps_its_warning(self):
        run = self.to_implement(["tasks", "acceptance-tests", "implement", "ai-review"])
        self.tools.files_on_disk[self.tools.work / ".claude" / "settings.json"] = HOOKS
        self.build(run)
        self.assertEqual(self.at(), ("parked", "ai-review"))
        self.warned("which run outside the deny list", ACCEPTS_HOOKS)
        self.assertTrue(self.load().hooks_pending)

    def test_a_stop_for_a_committed_secret_keeps_its_warning(self):
        run = self.to_implement()
        self.tools.secrets = ["app.py:3"]
        self.build(run)
        self.assertEqual(self.at(), ("parked", "implement"))
        self.warned("committed what looks like a secret: app.py:3", KEEPS_SECRET)

    def test_the_warning_stays_where_the_run_cannot_go_back(self):
        run = self.to_implement()
        self.tools.secrets = ["app.py:3"]
        before = self.build(run).reason
        with mock.patch.object(self.engine, "_send_back", side_effect=ToolError("no ticket")), self.assertRaises(ToolError):
            self.leave("--done-line", "1", NEW)
        self.assertTrue(self.load().reason.startswith(f"{before}\n\nDone line 1 is saved"), self.load().reason)

    def test_a_run_that_cannot_go_back_offers_only_the_way_to_new_tests(self):
        self.to_implement()
        with mock.patch("workshop.ticket_copy.live", side_effect=ToolError("no ticket")), self.assertRaises(ToolError):
            self.leave("--done-line", "1", NEW)
        reason = self.load().reason
        self.assertIn("workshop send-to repo/DE-1 acceptance-tests", reason)
        self.assertNotIn("workshop answer", reason)
        self.assertIn("old hidden tests", reason)

    def test_the_review_a_run_left_offers_no_recommendation_to_go_with(self):
        run = self.to_implement(["tasks", "acceptance-tests", "implement", "ai-review"])
        self.build(run)
        run = self.load()
        self.engine._park(run, f"{REVIEW_CALL}.", "question")
        self.engine.save(run)
        self.assertIn("recommendation", self.engine.choices(run)[0][0][0])
        self.assertEqual(self.engine.choices(self.leave("--done-line", "1", NEW))[0], [("Run it again", "retry", "")])

    def test_a_kill_as_the_line_is_saved_leaves_the_run_stopped_with_the_note(self):
        write = Path.write_text

        def killed(path, *args, **kwargs):
            if path.name == "tasks.md":
                raise KeyboardInterrupt
            return write(path, *args, **kwargs)

        for at, death in (("the write", mock.patch.object(Path, "write_text", killed)), ("just after", mock.patch.object(Engine, "_send_back", side_effect=KeyboardInterrupt))):
            with self.subTest(at=at):
                self.setUp()
                self.to_implement()
                with death, self.assertRaises(KeyboardInterrupt):
                    self.leave("--done-line", "1", NEW)
                started = len(self.tools.started)
                run = self.tick(2)
                self.assertEqual((self.at(), run.unread_note, len(self.tools.started)), (("parked", "implement"), True, started))
                self.assertIn("Leave it again before you retry", run.reason)
                run = self.leave("--done-line", "1", NEW)
                self.assertEqual(self.at(), ("parked", "acceptance-tests"))
                self.assertNotIn("cut short", run.reason)
                self.assertIn(NEW, self.file("tasks.md"))

    def test_a_kill_before_the_note_is_saved_leaves_no_trace_of_the_new_line(self):
        self.to_implement()
        with mock.patch.object(self.engine, "save", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.leave("--done-line", "1", NEW)
        answers_md = self.kept() / "answers.md"
        self.assertNotIn(NEW, answers_md.read_text(encoding="utf-8") if answers_md.exists() else "")
        self.assertNotIn(NEW, self.file("tasks.md"))
        self.leave("--done-line", "1", NEW)
        self.assertEqual(answers_md.read_text(encoding="utf-8").count(SAID), 1)

    def test_a_kill_after_the_move_leaves_a_stopped_run_stopped_with_its_warning(self):
        run = self.to_implement()
        self.tools.secrets = ["app.py:3"]
        before = self.build(run).reason
        with mock.patch.object(self.engine, "_park", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.leave("--done-line", "1", NEW)
        started = len(self.tools.started)
        run = self.tick(2)
        self.assertEqual((self.at(), len(self.tools.started)), (("parked", "implement"), started))
        self.assertTrue(run.reason.startswith(f"{before}\n\nThe note at "), run.reason)
        run = self.leave("--done-line", "1", NEW)
        self.assertEqual(self.at(), ("parked", "acceptance-tests"))
        self.assertTrue(run.reason.startswith(f"{before}\n\nYou stopped it at "), run.reason)

    def test_a_kill_while_the_tests_are_written_asks_for_the_note_again_too(self):
        self.to_implement()
        self.leave("--done-line", "1", NEW)
        self.assertEqual(self.at(), ("running", "acceptance-tests"))
        with mock.patch.object(Path, "write_text", side_effect=KeyboardInterrupt), mock.patch.object(self.engine, "save", self.engine.store.save), self.assertRaises(KeyboardInterrupt):
            self.leave("--done-line", "2", NEW)
        self.assertEqual(self.at(), ("parked", "acceptance-tests"))
        self.assertIn("Leave it again before you retry", self.load().reason)

    def test_only_that_line_changes_in_a_list_or_a_table(self):
        listed = "## Done when\n\n1. One\n   goes on\n2. Two\n\n## Limits\n\n- One\n"
        self.assertEqual(hidden.reworded(listed, 1, "New"), "## Done when\n\n1. New\n2. Two\n\n## Limits\n\n- One\n")
        table = "## Done when\n\n| Line | How |\n| --- | --- |\n| One | a \\| b |\n| Two | c |\n"
        self.assertEqual(hidden.reworded(table, 1, "x | y"), table.replace("| One |", "| x \\| y |"))

    def test_what_it_refuses(self):
        run = self.to_implement()
        for argv, said in (
            (["x", "two", "--no-done-line"], "Say `workshop note"),
            (["x", "--no-done-line", "--done-line", "1", "y"], "Say `workshop note"),
            ([" ", "--no-done-line"], "Say `workshop note"),
            (["x", "--stop-it"], "Say `workshop note"),
            (["x", "--done-line", "1"], "Say `workshop note"),
            (["x", "--done-line", "1", "--stop"], "Say `workshop note"),
            (["x", "--done-line", "1", "y", "--done-line", "2", "z"], "changes one done line"),
            (["x", "--done-line", "9", "y"], "isn't the number of a done line"),
            (["Fix tests/test_lock.py", "--no-done-line"], "names a hidden test"),
        ):
            with self.subTest(argv=argv), self.assertRaisesRegex(ToolError, said):
                note.note(self.engine, ["note", "DE-1", *argv])
        self.assertEqual(self.load(), run)
        run.status = "done"
        self.engine.save(run)
        with self.assertRaisesRegex(ToolError, "has finished"):
            self.leave()


class Shown(unittest.TestCase):
    setUp = test_asks.Listed.setUp
    save, run_main = test_asks.Listed.save, test_asks.Listed.run_main

    def test_status_marks_a_run_with_an_unread_note(self):
        for read in (False, True):
            self.save("1", guidance=[{"text": SAID, "read": read, "planned": False}])
            with self.subTest(read=read):
                self.assertEqual("a note no build step has read" in "".join(self.run_main("status")[1:]), not read)
                self.assertEqual(json.loads(self.run_main("status", "--json")[1])["runs"][0]["unread_note"], not read)

    def test_a_run_saved_before_notes_still_loads(self):
        self.save("1")
        path = self.store.path("r", "1")
        old = json.loads(path.read_text(encoding="utf-8"))
        del old["guidance"]
        self.assertFalse(run_from(json.dumps(old), Path("run.json")).unread_note)

    def test_the_lead_and_the_skill_say_when_to_use_each_form(self):
        root = Path(__file__).resolve().parents[1]
        for path in (root / "lead-chat.md", root.parents[1] / "claude/skills/operate-workshop/SKILL.md"):
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertTrue("workshop note" in text and "--stop" in text and "--done-line" in text)


if __name__ == "__main__":
    unittest.main()
