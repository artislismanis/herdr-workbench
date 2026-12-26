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
from workshop.features import asks
from workshop.reason_codes import COMMITTED_SECRET
from workshop.shell import ToolError
from workshop.sources import Comment
from workshop.tick import advance_all, resume_answers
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


class PromptUp(test_send_to.Sends):
    """An agent at a prompt in its pane, whose words herdr refuses."""

    def setUp(self):
        super().setUp()
        real = self.tools.prompt

        def prompt(name, text):
            if self.tools.statuses.get(name) == "blocked":
                raise ToolError('herdr agent failed: {"error":{"code":"agent_blocked"}}')
            real(name, text)

        self.tools.prompt = prompt

    def under_way(self, step):
        self.setUp()
        run = self.engine.advance(self.at(step, "working"))
        self.agent = run.step_agent or run.agent
        return run

    def at_prompt(self, step, minutes=11):
        """A real run that stopped on a prompt in the pane, or at its deadline with more minutes."""
        run = self.under_way(step)
        self.tools.statuses[self.agent] = "blocked"
        self.engine.advance(run)
        now = self.engine.clock()
        self.engine.clock = lambda: now + minutes * 60
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason_code), ("stop", "question" if minutes == 11 else "broken"), run.reason)
        return run

    def asking(self, step):
        """A real run that waits on its agent's question, whose agent then came to a prompt."""
        run = self.under_way(step)
        self.engine._ask_file(run).write_text("Ask: Which API?\nWhy now: Two exist.\nOption 1: v1, as it is old.\nOption 2: v2, as it is new.\nRecommendation: 2, as I read both.\n", encoding="utf-8")
        self.tools.statuses[self.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason_code), ("wait", "question"), run.reason)
        self.tools.statuses[self.agent] = "blocked"
        return run

    def planned(self):
        """A plan that ended with a question, whose agent then came to a prompt."""
        run = self.under_way("tasks")
        (self.kept() / "tasks.md").write_text("Nothing says which API.\n\nVERDICT: BLOCKED\n", encoding="utf-8")
        self.tools.statuses[self.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.reason_code, run.phase), ("stop", "question", ""), run.reason)
        self.tools.statuses[self.agent] = "blocked"
        return run

    def say(self, way, command, words="Use v2"):
        """Says it, and returns what workshop said back."""
        if way in ("comment", "plain comment"):
            run = self.engine.store.find("repo/DE-1")
            self.source.comments = lambda key, since: [Comment(run.blocked_at + 1, True, "me", words if way == "plain comment" else f"/ai {command} {words}")]
            self.engine.unblock(run)
            return self.source.reports[-1]
        code, _, err = self.run_main(command, "repo/DE-1", words, **BOARD if way == "board" else TERMINAL)
        self.assertEqual(code, 1)
        return err

    def refused(self, way, command):
        """Asserts that this is refused and changes nothing, other than the one reply to a comment."""
        files, reports, *rest = self.all_of_it()
        run = self.engine.store.find("repo/DE-1")
        said = self.say(way, command)
        if "comment" not in way:
            self.assertEqual(self.all_of_it(), (files, reports, *rest))
        after = self.engine.store.find("repo/DE-1")
        after.blocked_at = run.blocked_at  # the one mark a reply to a comment leaves
        self.assertEqual((after, self.engine.store.events(after)), (run, self.engine.store.events(run)))
        self.assertLessEqual(len(self.source.reports), len(reports) + ("comment" in way))
        self.assertFalse((self.kept() / "answers.md").exists())
        self.assertIn("Nothing was done.", said)
        return said

    def test_an_answer_to_a_prompt_that_is_still_up_is_refused_and_the_run_carries_on_from_its_pane(self):
        for step, way in itertools.product(("tasks", "build", "ai-review"), ("terminal", "board", "comment")):
            with self.subTest(step=step, way=way):
                run = self.at_prompt(step)
                self.assertNotIn("answer", [command for _, command, _ in self.engine.choices(run)[0]] + [self.engine.choices(run)[2]])
                said = self.refused(way, "answer")
                self.assertIn("answer it in the pane, and the run carries on by itself", said)
                self.assertNotRegex(said, r"(workshop|/ai) answer")
                self.tools.statuses[self.agent] = "idle"
                advance_all(self.engine)
                self.assertIn("unparked", [e["type"] for e in self.engine.store.events(run)])

    def test_each_command_that_refusal_names_works_while_the_prompt_is_up(self):
        for step, names in (("tasks", {"override", "send-to"}), ("build", {"retry", "override", "send-to"})):
            self.at_prompt(step)
            self.assertEqual(set(re.findall(r"`workshop ([a-z-]+) ", self.say("terminal", "answer"))), names)
            for name in names:
                with self.subTest(step=step, name=name):
                    self.at_prompt(step)
                    words = [{"tasks": "build", "build": "tasks"}[step], "Use v2"] if name == "send-to" else ["Use v2"]
                    code, _, err = self.run_main(name, "repo/DE-1", *words, **TERMINAL)
                    self.assertEqual((code, self.now_at()[0]), (0, "working"), err)

    def test_words_for_an_agent_at_a_prompt_are_refused_at_each_other_stop(self):
        stands = {
            "asks": (lambda: self.asking("build"), "answer", ("terminal", "board", "comment", "plain comment")), "asks in the plan": (lambda: self.asking("tasks"), "answer", ("terminal", "plain comment")),
            "plan ended": (self.planned, "answer", ("terminal", "board", "comment", "plain comment")), "plan ended, retry": (self.planned, "retry", ("terminal", "comment")),
            "deadline": (lambda: self.at_prompt("tasks", 10000), "retry", ("terminal", "board", "comment", "plain comment")), "prompt": (lambda: self.at_prompt("tasks"), "retry", ("terminal", "comment", "plain comment")),
        }
        for name, (stand, command, ways) in stands.items():
            for way in ways:
                with self.subTest(name=name, way=way):
                    stand()
                    self.assertIn("Answer the prompt in the pane, and " + ("the run carries on by itself" if name == "prompt" else "send this again"), self.refused(way, command))
                    self.tools.statuses[self.agent], before = "idle", len(self.tools.prompts)
                    code, _, err = self.run_main(command, "repo/DE-1", "Use v2", **TERMINAL)
                    self.assertEqual((code, self.now_at()[0], len(self.tools.prompts)), (0, "working", before + 1), err)
                    self.assertIn("Use v2", self.tools.prompts[-1][1])

    def test_each_command_a_send_to_its_own_step_names_works_there(self):
        first, still = "Answer the prompt in the pane of its agent first. Then use", "answer it in the pane, and the run carries on by itself. Or use"
        stands = {
            "prompt, plan": (lambda: self.at_prompt("tasks"), "tasks", still, {"override"}), "prompt, build": (lambda: self.at_prompt("build"), "build", "runs it again", {"retry"}),
            "deadline, plan": (lambda: self.at_prompt("tasks", 10000), "tasks", first, {"retry", "override"}), "deadline, build": (lambda: self.at_prompt("build", 10000), "build", "runs it again", {"retry"}),
            "plan ended": (self.planned, "tasks", first, {"answer", "retry", "override"}), "review asks": (lambda: self.asking("ai-review"), "ai-review", first, {"answer"}),
        }
        for name, (stand, step, says, names) in stands.items():
            for command in names:
                with self.subTest(name=name, command=command):
                    stand()
                    before = self.all_of_it()
                    code, _, err = self.run_main("send-to", "repo/DE-1", step, "Use v2", **TERMINAL)
                    self.assertEqual((code, self.all_of_it()), (1, before), err)
                    self.assertIn(says, err)
                    self.assertEqual(set(re.findall(r"`workshop ([a-z-]+) ", err)), names)
                    if says == first:
                        self.tools.statuses[self.agent] = "idle"
                    code, _, err = self.run_main(command, "repo/DE-1", "Use v2", **TERMINAL)
                    self.assertEqual((code, self.now_at()[0]), (0, "working"), err)

    def queued(self, step, status="blocked"):
        """A real run whose answer waits for a slot, as herdr was silent, and whose agent then has this status."""
        run = self.asking(step)
        self.engine.full, self.tools.unanswered = lambda: True, {self.agent}
        self.assertTrue(self.engine.answer(run, "Use v2").queued_at)
        self.tools.statuses[self.agent], self.tools.unanswered = status, set()

    def test_each_command_a_send_to_its_own_step_names_works_where_an_answer_is_queued(self):
        for step, status in itertools.product(("tasks", "build", "ai-review"), ("blocked", "idle", "gone")):
            with self.subTest(step=step, status=status):
                self.queued(step, status)
                before = self.all_of_it()
                code, _, err = self.run_main("send-to", "repo/DE-1", step, "Use v2", **TERMINAL)
                self.assertEqual((code, self.all_of_it()), (1, before), err)
                self.assertEqual(re.findall(r"`workshop ([a-z-]+) ", err), ["retry"])
                first = "Answer the prompt in the pane of its agent first" in err
                self.assertEqual(first, (step, status) == ("tasks", "blocked"))  # the others start a new agent
                if first:
                    self.tools.statuses[self.agent] = "idle"
                code, _, err = self.run_main("retry", "repo/DE-1", "Use v2", **TERMINAL)
                self.assertEqual((code, self.now_at()), (0, ("working", step)), err)

    def test_a_retry_of_a_queued_answer_at_a_prompt_is_refused_and_the_answer_still_goes(self):
        self.queued("tasks")
        before, sent = self.all_of_it(), len(self.tools.prompts)
        said = self.say("terminal", "retry")
        self.assertIn("Nothing was done. Answer the prompt in the pane, and send this again.", said)
        self.assertEqual(self.all_of_it(), before)
        self.tools.statuses[self.agent], self.engine.full = "idle", lambda: False
        resume_answers(self.engine)
        self.assertEqual((self.now_at()[0], len(self.tools.prompts)), ("working", sent + 1))
        self.assertIn("Use v2", self.tools.prompts[-1][1])

    def test_a_pass_of_a_step_that_waits_to_try_again_names_a_command_that_works(self):
        self.at("ci", "working", wake_at=self.engine.clock() + 600)
        code, _, err = self.run_main("override", "repo/DE-1", **TERMINAL)
        self.assertEqual((code, re.findall(r"`workshop ([a-z-]+) ", err)), (1, ["drop"]), err)
        code, _, err = self.run_main("drop", "repo/DE-1", **TERMINAL)
        self.assertEqual((code, self.engine.store.find("repo/DE-1").landed), (0, "dropped"), err)

    def test_a_send_past_a_secret_says_to_answer_the_prompt_before_a_retry(self):
        for status, said in (("blocked", "Take it out, answer the prompt in the pane of its agent, then `workshop retry"), ("idle", "Take it out, then `workshop retry")):
            with self.subTest(status=status):
                self.setUp()
                self.at("build", pipeline="ticket-solo", agent="a", pane="p", reason=f"build {COMMITTED_SECRET}.", reason_code="rule")
                self.tools.statuses["a"] = status
                code, _, err = self.run_main("send-to", "repo/DE-1", "qa", **TERMINAL)
                self.assertEqual((code, said in err), (1, True), err)

    def test_a_decision_with_no_card_to_read_says_to_answer_the_prompt_first(self):
        run = self.asking("build")
        for status, said in (("blocked", "Answer the prompt in the pane of its agent first. Then run `workshop answer"), ("idle", "Run `workshop answer")):
            with self.subTest(status=status):
                self.tools.statuses[self.agent] = status
                with mock.patch.object(asks, "cards", side_effect=OSError("No report.")), self.assertRaises(ToolError) as refused:
                    asks.decide_one(self.engine, {}, "1", asks.run_row(self.engine, run, [], [run], False), "v2")
                self.assertIn(f"card can't be read. {said}", str(refused.exception))

    def test_a_refusal_at_another_stop_says_to_answer_the_prompt_first(self):
        self.asking("build")
        self.assertIn("Answer the prompt in the pane of its agent first. Then use `workshop answer repo/DE-1", self.refused("terminal", "retry"))

    def test_a_retry_with_a_note_gives_it_to_a_new_agent(self):
        for minutes in (11, 10000):
            with self.subTest(minutes=minutes):
                self.at_prompt("build", minutes)
                code, _, err = self.run_main("retry", "repo/DE-1", "Use v2", **TERMINAL)
                run = self.engine.store.find("repo/DE-1")
                self.assertEqual((code, run.stands), (0, "working"), err)
                self.assertNotEqual(run.step_agent, self.agent)
                self.assertIn("Use v2", (self.kept() / "answers.md").read_text(encoding="utf-8"))
                self.assertIn("answers.md", self.tools.prompts[-1][1])

    def test_an_answer_workshop_sends_waits_for_the_prompt_and_then_goes_once(self):
        for way in ("operator", "slot"):
            with self.subTest(way=way):
                run = self.asking("build")
                if way == "slot":
                    self.tools.statuses[self.agent] = "idle"
                    self.engine.full = lambda: True
                    with mock.patch.object(self.engine, "_open_to_a_note", return_value=False):
                        run = self.engine.answer(run, "Use v2")
                    self.assertTrue(run.queued_at)
                    self.tools.statuses[self.agent], self.engine.full = "blocked", lambda: False
                    resume_answers(self.engine)
                else:
                    self.engine.answer(run, "Use v2", who="The Operator", person=False, replied=True)
                run, before = self.engine.store.find("repo/DE-1"), len(self.tools.prompts)
                self.assertEqual((run.stands, run.reason_code, "Use v2" in run.current["answered"]), ("stop", "question", True))
                self.refused_answer_kept()
                self.tools.statuses[self.agent] = "idle"
                advance_all(self.engine)
                run = self.engine.store.find("repo/DE-1")
                self.assertEqual((run.stands, len(self.tools.prompts), "answered" in run.current), ("working", before + 1, False))
                self.assertEqual(self.tools.prompts[-1][0], self.agent)
                self.assertIn("Use v2", self.tools.prompts[-1][1])

    def test_words_that_wait_go_with_a_retry_made_first_and_never_again(self):
        run = self.asking("build")
        self.engine.answer(run, "Use v2", person=False, replied=True)
        self.tools.statuses[self.agent], before = "idle", len(self.tools.prompts)
        code, _, err = self.run_main("retry", "repo/DE-1", "And keep v1", **TERMINAL)
        self.assertEqual((code, len(self.tools.prompts)), (0, before + 1), err)
        self.assertRegex(self.tools.prompts[-1][1], r"(?s)Use v2.*And keep v1")
        self.assertNotIn("answered", self.engine.store.find("repo/DE-1").current)

    def refused_answer_kept(self):
        """A second answer is refused, and leaves the one that waits as it was."""
        before = self.all_of_it()
        self.assertIn("answer it in the pane", self.say("terminal", "answer", "Use v3"))
        self.assertEqual(self.all_of_it(), before)

    def test_an_offer_workshop_closes_itself_stops_no_answer(self):
        self.asking("build")
        self.tools.prompt = lambda name, text: self.tools.prompts.append((name, text))  # as the real one closes the offer first
        run = self.engine.store.find("repo/DE-1")
        self.tools.screens[run.step_pane or run.pane] = "Not now | Don't show again"
        self.assertEqual(self.run_main("answer", "repo/DE-1", "Use v2", **TERMINAL)[0], 0)
        self.assertIn("Use v2", self.tools.prompts[-1][1])

    def test_a_gate_takes_your_no_while_the_agent_is_at_a_prompt(self):
        run = self.at("approve", "wait", "gated", agent="a", pane="p")
        run.current.pop("then")  # a gate that names no step takes a note alone
        self.engine.save(run)
        self.tools.statuses["a"] = "blocked"
        code, _, err = self.run_main("send-to", "repo/DE-1", "Use v2", **TERMINAL)
        self.assertEqual((code, self.now_at()), (0, ("stop", "approve")), err)

    def test_no_answer_from_herdr_refuses_nothing(self):
        self.asking("build")
        self.tools.unanswered = {self.agent}
        self.assertEqual(self.run_main("answer", "repo/DE-1", "Use v2", **TERMINAL)[0], 0)

    def test_a_run_with_no_agent_asks_herdr_for_none(self):
        run = self.at("tasks", agent="", reason_code="broken")
        with mock.patch.object(self.tools, "agent_status", side_effect=FileNotFoundError("herdr")), mock.patch.object(self.engine, "retry", return_value=run) as retried:
            code, _, err = self.run_main("approve", "repo/DE-1", **TERMINAL)
            self.assertEqual(code, 1)
            self.assertIn("takes no `approve`", err)
            code, _, err = self.run_main("retry", "repo/DE-1", "Use v2", **TERMINAL)
        self.assertEqual((code, retried.call_count), (0, 1), err)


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
    setattr(PromptUp, name, None)


if __name__ == "__main__":
    unittest.main()
