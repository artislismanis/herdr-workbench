"""An answer at a step that ended with a question starts it again: docs/reference/commands.md, Answering a stop."""

import isolation  # noqa: F401
import itertools
import re
import unittest
from pathlib import Path
from unittest import mock

import test_reviews_together
import test_send_to
from workshop import __main__ as cli
from workshop.engine_base import MERGING, Park
from workshop.sources import Comment
from workshop.tick import resume_answers
from test_retry_hooks_person import BOARD, TERMINAL

WORDS = 'Use "v2" and \'v1\',\n\nkeep {run}, {out} and {{this}}.\nĀčē Жя 中'

class Answers(test_send_to.Sends):
    def ended(self, step):
        """A real run whose agent ended this step with the verdict that asks you."""
        self.setUp()
        if step == "ai-review":
            return self.review("")
        run = self.at(step, "working")
        run = self.engine.advance(run)
        (self.kept() / "tasks.md").write_text("Nothing says which API.\n\nVERDICT: BLOCKED\n", encoding="utf-8")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual(self.now_at(), ("stop", step), run.reason)
        return run

    def prompt_file(self, since):
        """The prompt file of the one prompt sent after the first `since`."""
        [(_, said)] = self.tools.prompts[since:]
        return Path(re.search(r"`(.+?\.md)`", said)[1]).read_text(encoding="utf-8")

    def test_an_answer_starts_a_step_that_ended_with_a_question_again_with_your_words(self):
        for step, way in itertools.product(("tasks", "ai-review"), ("terminal", "board", "comment")):
            with self.subTest(step=step, way=way):
                run = self.ended(step)
                self.assertEqual(run.reason_code, "question")
                before = len(self.tools.prompts)
                if way == "comment":
                    run.blocked_at = 900.0
                    self.engine.save(run)
                    self.source.comments = lambda key, since: [Comment(901.0, True, "me", f"/ai answer {WORDS}")]
                    self.engine.unblock(run)
                else:
                    code, _, err = self.run_main("answer", "repo/DE-1", WORDS, **BOARD if way == "board" else TERMINAL)
                    self.assertEqual(code, 0, err)
                self.assertEqual(self.now_at(), ("working", step))
                prompt = self.prompt_file(before)
                self.assertIn(f"answered:\n\n{WORDS}\n\nIt's also in", prompt)
                self.assertIn(WORDS, (self.kept() / "answers.md").read_text(encoding="utf-8"))

    def test_retry_override_and_send_to_still_work_at_a_step_that_ended_with_a_question(self):
        for step, after in (("tasks", "build"), ("ai-review", "pr-text")):
            for command, words, lands in (("retry", ("Go on",), step), ("override", ("Fine",), after), ("send-to", ("build", "Again"), "build")):
                with self.subTest(step=step, command=command):
                    self.ended(step)
                    code, _, err = self.run_main(command, "repo/DE-1", *words, **TERMINAL)
                    self.assertEqual((code, self.now_at()), (0, ("working", lands)), err)

    def test_your_words_are_sent_once(self):
        run = self.ended("tasks")
        run = self.engine.answer(run, "Use v2")
        self.assertNotIn("answered", run.current)
        (self.kept() / "tasks.md").write_text("Done.\n\nVERDICT: READY\n", encoding="utf-8")
        self.tools.statuses[run.agent], before = "idle", len(self.tools.prompts)
        self.assertEqual(self.engine.advance(run).current["id"], "build")
        self.assertNotIn("answered:", self.prompt_file(before))

    def test_your_words_never_follow_the_run_to_another_step(self):
        for command in (("override", "Fine"), ("send-to", "build", "Again")):
            with self.subTest(command=command):
                run = self.ended("tasks")
                self.tools.statuses[run.agent] = "gone"
                with mock.patch.object(self.engine, "_prompt_agent", side_effect=Park("No pane.", "broken")):
                    run = self.engine.answer(run, "Use v2")
                self.assertEqual((run.stands, "Use v2" in run.current["answered"]), ("stop", True))
                before = len(self.tools.prompts)
                code, _, err = self.run_main(command[0], "repo/DE-1", *command[1:], **TERMINAL)
                self.assertEqual((code, self.now_at()), (0, ("working", "build")), err)
                self.assertNotIn("answered:", self.prompt_file(before))

    def test_an_answer_that_waits_for_a_slot_has_its_words_in_the_prompt(self):
        run = self.ended("tasks")
        self.tools.statuses[run.agent] = "gone"
        self.engine.full, before = lambda: True, len(self.tools.prompts)
        with mock.patch.object(cli, "set_room"):  # or the config's room replaces the full one
            self.assertEqual(self.run_main("answer", "repo/DE-1", "Use v2", **TERMINAL)[0], 0)
        self.assertEqual((bool(self.engine.store.find("repo/DE-1").queued_at), len(self.tools.prompts)), (True, before))
        self.engine.full = lambda: False
        resume_answers(self.engine)
        self.assertIn("Use v2", self.prompt_file(before))

    def test_the_same_answer_twice_starts_the_step_once(self):
        for full in (False, True):
            with self.subTest(full=full):
                run = self.ended("tasks")
                self.tools.statuses[run.agent] = "gone" if full else "idle"
                self.engine.full, sent = lambda: full, len(self.tools.prompts)
                with mock.patch.object(cli, "set_room"):
                    self.assertEqual(self.run_main("answer", "repo/DE-1", "Use v2", **TERMINAL)[0], 0)
                    before = self.all_of_it()
                    self.assertEqual(self.run_main("answer", "repo/DE-1", "Use v2", **TERMINAL)[0], 1)
                self.assertEqual((self.all_of_it(), len(self.tools.prompts)), (before, sent + (not full)))

    def test_an_answer_runs_the_review_again_and_ends_your_go(self):
        url = "https://github.com/o/r/pull/9"
        run = self.ended("ai-review")
        run.pr, run.passed = url, {"ai-review": ["tree", "head"]}
        self.engine.save(run)
        self.engine.store.write(MERGING, {url: {"run": "repo/DE-1"}})
        before = len(self.tools.prompts)
        self.assertEqual(self.run_main("answer", "repo/DE-1", "Use v2", **TERMINAL)[0], 0)
        self.assertEqual((self.engine.store.read(MERGING), self.engine.store.find("repo/DE-1").passed, len(self.tools.prompts)), ({}, {}, before + 1))


class AnotherStepFirst(test_reviews_together.Case):
    def stopped(self):
        """A run whose `qa` ended with a question."""
        self.run.pipeline["steps"][3] |= {"verdict": ["PASS", "BLOCKED"], "then": {"BLOCKED": {"park": "It asks."}}}
        self.through("Done\n", test_reviews_together.PASS, test_reviews_together.PASS, test_reviews_together.report("BLOCKED"))
        self.assertEqual((self.run.stands, self.at(), self.run.reason_code), ("stop", "qa", "question"))

    def test_a_clash_fix_put_in_front_leaves_your_words_for_the_step_that_asked(self):
        self.stack()
        self.stopped()
        self.clash_below()
        self.run = self.engine.answer(self.run, WORDS)
        self.assertEqual(self.at(), "restack")
        self.assertNotIn(WORDS, self.sent("restack"))
        self.tools.ancestor, self.tools.conflict = True, False
        self.finish(test_reviews_together.report("DONE"))
        while self.at() != "qa":
            self.assertNotIn(WORDS, self.sent(self.at()))
            self.finish(test_reviews_together.PASS)
        self.assertIn(WORDS, self.sent("qa"))

    def test_your_words_outlast_an_answer_to_the_step_that_ran_first(self):
        self.stopped()
        self.tools.build, self.tools.fixed = self.tools.build + 1, ["a.py"]
        self.run = self.engine.answer(self.run, WORDS)
        self.assertEqual(self.at(), "ai-review")
        self.engine._park(self.run, "ai-review asks for your call.", "question")
        self.tools.statuses[self.run.step_agent] = "gone"
        self.run = self.engine.answer(self.run, "It is fine")
        self.assertIn("It is fine", self.sent("ai-review"))
        while self.at() != "qa":
            self.finish(test_reviews_together.PASS)
        self.assertIn(WORDS, self.sent("qa"))
        self.assertNotIn("It is fine", self.sent("qa"))


for name in [name for name in dir(test_send_to.Sends) if name.startswith("test_")]:
    setattr(Answers, name, None)  # its tests run in test_send_to.py


if __name__ == "__main__":
    unittest.main()
