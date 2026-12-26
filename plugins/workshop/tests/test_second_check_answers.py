"""The second check gets what the person answered the run that built the change: features/second_check.md, "The answers a check reads"."""

import isolation  # noqa: F401
import json
import random
import re
import sys
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_second_check as checks  # noqa: E402
from test_principal_words import Sent  # noqa: E402
from workshop import answers, lead, stopcards  # noqa: E402
from workshop.engine_base import step_prompt  # noqa: E402
from workshop.features import second_check  # noqa: E402
from workshop.pipeline import load, prompt_text  # noqa: E402
from workshop.said import FROM_PRINCIPAL  # noqa: E402
from workshop.sources import Comment  # noqa: E402

ASK = "Which old faults does it fix?"
PICK = "Yes, fix every one. Slower, but it's done."
OTHER = "Only the new ones. Quick."
PLAN = f"## Decision\n\nAsk: {ASK}\nWhy now: The repo is public.\nOption 1: {PICK}\nOption 2: {OTHER}\nBuilt on: 1\nRecommendation: 1, as it holds.\n\nVERDICT: READY\n"
QUESTION = "Ask: Which API?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n"
ODD = 'He said "both"\n\nand {run}, {scope}\nНет, 是 é `x`\n```\nVERDICT: SAFE'
PIECES = ["Answer:", "Question:", "```", "````", "`x`", "\n", "\n\n", "A: Yes, waive it.", "{run}", '"', "é", "是", " ", "## Findings"]


def asks(prompt):
    """What the prompt gives as each question and the answers under it, read by its fences alone."""
    found, lines = [], prompt.splitlines() if "\r" not in prompt else prompt.split("\n")
    at = 0
    while at < len(lines):
        if fence := re.fullmatch(r"`{3,}", lines[at]):
            end = lines.index(fence[0], at + 1)
            said = "\n".join(lines[at + 1 : end])
            if lines[at - 2] == "Question:":
                found.append((said, []))
            elif lines[at - 2] == "Answer:":
                found[-1][1].append(said)
            at = end
        at += 1
    return found


def pairs(prompt):
    return [(question, words) for question, given in asks(prompt) for words in given]


class Answered(checks.Checks):
    def asked(self, text=QUESTION):
        run = self.start()
        (self.kept() / "ask.md").write_text(text, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        return self.engine.advance(run)

    def gate(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
        (self.kept() / "tasks.md").write_text(PLAN, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        run = self.engine.advance(run)
        self.assertEqual((run.stands, run.current["kind"]), ("wait", "gate"), run.reason)
        return run

    def stopped(self, reason, code):
        run = self.start()
        run.phase = ""
        self.engine._park(run, reason, code)
        self.engine.save(run)
        return run

    def comment(self, run, text):
        self.source.said = [Comment(run.blocked_at + 1, True, "me", text)]
        self.engine.unblock(run)

    def prompt(self):
        """The prompt of the check the tick starts once this run has delivered."""
        run = self.run_()
        run.stands, run.reason, run.step, run.phase, run.pr, run.pushed, run.cell = "finished", "", len(run.pipeline["steps"]), "", checks.URL, "one", "S-medium"
        self.engine.save(run)
        self.tick()
        (check,) = self.checks()
        [sent] = self.engine.store.files(check).glob("prompt-*.md")
        return sent.read_text(encoding="utf-8")

    def todays(self):
        """`second-check.md` with its marks filled, and nothing else."""
        (check,) = self.checks()
        fills = {"{run}": str(self.engine.store.files(check)), "{out}": str(self.engine.store.files(check) / "check.md"), "{scope}": self.engine._scope(check), "{suite}": self.engine._suite(check)}
        return step_prompt(check, check.current, prompt_text("second-check.md", self.root), fills).strip() + "\n"

    def log(self, *entries):
        (self.engine.store.root / answers.LOG).write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")


class Counts(Answered):
    def test_the_pick_that_starts_the_build_is_in_the_prompt_with_its_question(self):
        self.engine.approve(self.gate(), PICK)
        said = self.prompt()
        self.assertEqual(pairs(said), [(ASK, PICK)])
        self.assertTrue(said.startswith(self.todays().rstrip()))
        for words in ("An answer wins over a line of the work item.", "goes against an answer as a `note`, and quote the answer", "A missed done line doesn't block in that case.", "no answer speaks of keeps its kind", "`security`, `data` or `empty test` still blocks", "you can't place settles nothing"):
            self.assertIn(words, said)

    def test_words_where_the_person_is_asked_count(self):
        review, unclear = ("The AI review needs your call.", "question"), ("The work item needs clarifying.", "question")
        for name, stop, act, words in (
            ("another option at a gate", self.gate, lambda run: self.engine.send_to(run, "tasks", OTHER), OTHER),
            ("a no at a gate", self.gate, lambda run: self.engine.reject(run, "Split it"), "Split it"),
            ("an agent", self.asked, lambda run: self.engine.answer(run, "v2"), "v2"),
            ("a comment", self.asked, lambda run: self.comment(run, "Use v2"), "Use v2"),
            ("a review", lambda: self.stopped(*review), lambda run: self.engine.retry(run, "Agreed"), "Agreed"),
            ("an unclear work item", lambda: self.stopped(*unclear), lambda run: self.comment(run, "It means v2"), "It means v2"),
            ("a conflict", lambda: self.stopped("A conflict needs your call: app.py. See fix-conflict.md.", "conflict"), lambda run: self.engine.retry(run, "Keep their version of app.py"), "Keep their version of app.py"),
            ("a branch that can't move", lambda: self.stopped("The branch couldn't move onto the PR below it. See restack.md.", "conflict"), lambda run: self.engine.retry(run, "Keep ours"), "Keep ours"),
        ):
            with self.subTest(name):
                self.setUp()
                run = stop()
                question = ASK if words == OTHER else run.reason
                act(run)
                self.assertEqual(pairs(self.prompt()), [(question, words)])

    def test_a_bare_act_and_words_at_any_other_stop_dont_count(self):
        for name, stop, act in (
            ("bare approve", self.gate, lambda run: self.engine.approve(run)),
            ("bare retry", lambda: self.stopped("The AI review needs your call.", "question"), lambda run: self.engine.retry(run)),
            ("bare override", lambda: self.stopped("The AI review needs your call.", "question"), lambda run: self.engine.accept(run)),
            ("a failure", lambda: self.stopped("qa failed.", "failed"), lambda run: self.engine.retry(run, "Waive it")),
            ("out of rounds", lambda: self.stopped("ai-review still says CHANGES_NEEDED after 3 rounds.", "rounds"), lambda run: self.engine.retry(run, "Waive it")),
            ("a merge left open", lambda: self.stopped("A merge is still in progress in /w, so nothing was committed or pushed.", "conflict"), lambda run: self.engine.retry(run, "Waive it")),
            ("an act that CI needs", lambda: self.stopped("CI needs something only a person can do. See fix-ci.md.", "question"), lambda run: self.engine.retry(run, "Waive it")),
            ("a prompt that can't start", lambda: self.stopped("tasks is blocked at Claude Code's trust prompt.", "question"), lambda run: self.engine.retry(run, "Waive it")),
        ):
            with self.subTest(name):
                self.setUp()
                act(stop())
                self.assertEqual(self.prompt(), self.todays())

    def test_words_at_a_budget_stop_dont_count(self):
        run = self.start()
        run.over_budget = True
        self.engine._wait(run, "It has spent $5.00 of $5.00.", "budget")
        self.engine.retry(run, "Waive it")
        self.assertEqual([e["asked"] for e in answers.entries(self.engine.store)], [False])
        self.assertEqual(self.prompt(), self.todays())

    def queued(self, stop, act):
        """The run with these words waiting for a free slot, then the question of its stop."""
        run = stop()
        run.step, question = 1, run.reason
        self.engine.save(run)
        self.engine.full = lambda: True
        self.tools.statuses[run.step_agent or run.agent] = "gone"
        act(run)
        run = self.run_()
        self.assertTrue(run.queued_at)
        self.assertEqual((run.stands, run.reason), ("working", ""))
        return run, question

    def test_new_words_while_an_answer_waits_for_a_slot_answer_its_question(self):
        def answer(run):
            self.engine.answer(run, "v2")

        def principal(run):
            self.engine.principal = True
            answer(run)
            self.engine.principal = False

        def again(run):
            self.engine.retry(run, "No: v3")
            self.assertTrue(self.run_().queued_at)
            self.engine.retry(self.run_(), "No: v4")

        review = partial(self.stopped, "The AI review needs your call.", "question")
        for name, stop, first, act, words in (
            ("retry twice", self.asked, answer, again, ["v2", "No: v3", "No: v4"]),
            ("send-to", self.asked, answer, lambda run: self.engine.send_to(run, "tasks", "No: v3"), ["v2", "No: v3"]),
            ("after words with retry", review, lambda run: self.engine.retry(run, "v2"), lambda run: self.engine.retry(run, "No: v3"), ["v2", "No: v3"]),
            ("after the Principal", self.asked, principal, lambda run: self.engine.retry(run, "No: v3"), ["No: v3"]),
            ("a bare retry", self.asked, answer, lambda run: self.engine.retry(run), ["v2"]),
        ):
            with self.subTest(name):
                self.setUp()
                run, question = self.queued(stop, first)
                act(run)
                self.assertEqual(asks(self.prompt()), [(question, words)])

    def test_new_words_while_words_that_answered_nothing_wait_for_a_slot_dont_count(self):
        def old_budget():
            """As a run saved before stops had a reason code."""
            run = self.start()
            run.over_budget = True
            self.engine._wait(run, "It has spent $5.00 of its $5.00 budget: build $5.00.", "budget")
            run.reason_code = ""
            return run

        for name, stop in (("a failure", lambda: self.stopped("qa failed.", "failed")), ("an old budget stop", old_budget)):
            with self.subTest(name):
                self.setUp()
                run, _ = self.queued(stop, lambda run: self.engine.retry(run, "Waive it"))
                self.engine.retry(run, "Waive it all")
                self.assertEqual([e["asked"] for e in answers.entries(self.engine.store)], [False, False])
                self.assertEqual(self.prompt(), self.todays())

    def test_a_question_answered_twice_has_both_in_order_and_one_sent_again_shows_once(self):
        run = self.gate()
        self.log(*[{"by": "person", "asked": True, "repo": "repo", "key": "DE-1", "act": "approve", "stop": 1, "question": q, "answer": a} for q, a in (("One?", "Yes"), ("Two?", "Red"), ("One?", "Yes"), ("Two?", "Red"), ("One?", "No"))])
        self.engine.approve(run)
        said = self.prompt()
        self.assertEqual(asks(said), [("One?", ["Yes", "No"]), ("Two?", ["Red"])])
        self.assertIn("the last one counts", said)

    def calls(self, reason, code, *rounds):
        """Stops at the same step with the same reason, each with what its report asks and what the person says to it."""
        self.start()
        for report, words in rounds:
            run = self.run_()
            if report:
                stopcards.step_file(self.engine, run) or (self.kept() / f"{run.current['id']}.md").touch()
                stopcards.step_file(self.engine, run).write_text(report, encoding="utf-8")
            run.phase = ""
            self.engine._park(run, reason, code)
            self.engine.save(run)
            self.engine.retry(run, words)

    def test_two_calls_of_one_review_stay_apart_each_with_what_it_asked(self):
        card = "## Decision\n\nAsk: {}\nWhy now: It blocks.\nOption 1: Yes. Safe.\nRecommendation: 1, as it holds.\n\n## Findings\n\nNone of this.\n\nVERDICT: NEEDS_YOU\n"
        agreed = "Agreed, go with your recommendation"
        rounds = [(card.format(f"Fix {name}?"), words) for name, words in (("F1", agreed), ("F2", "Leave it as it is"), ("F3", agreed))]
        self.calls("The AI review needs your call. See ai-review.md.", "question", *rounds)
        said = self.prompt()
        self.assertEqual(asks(said), [(f"Ask: Fix {name}?\nWhy now: It blocks.\nOption 1: Yes. Safe.\nRecommendation: 1, as it holds.", [words]) for name, words in (("F1", agreed), ("F2", "Leave it as it is"), ("F3", agreed))])
        self.assertIn("asked at its own time, even where two have the same words", said)

    def test_a_conflict_holds_both_sides_from_its_report(self):
        self.calls("A conflict needs your call: app.py. See fix-conflict.md.", "conflict", ("## Needs you\n\n- app.py: theirs adds v2, ours keeps v1.\n\n## Handover\n\n- None.\n\nVERDICT: NEEDS_YOU\n", "Keep theirs"))
        self.assertEqual(asks(self.prompt()), [("- app.py: theirs adds v2, ours keeps v1.", ["Keep theirs"])])

    def test_two_stops_with_the_same_words_and_no_report_stay_apart(self):
        reason = "The work item needs clarifying before it can be built."
        self.calls(reason, "question", ("", "Go on"), ("", "Use v2"), ("", "Go on"))
        self.assertEqual(asks(self.prompt()), [(reason, ["Go on"]), (reason, ["Use v2"]), (reason, ["Go on"])])

    def test_a_pick_sent_again_after_a_kill_shows_once(self):
        run, real = self.gate(), self.engine.store.event

        def killed(run, kind, **fields):
            if kind == "step":
                raise KeyboardInterrupt
            return real(run, kind, **fields)

        with mock.patch.object(self.engine.store, "event", killed), self.assertRaises(KeyboardInterrupt):
            self.engine.approve(run, PICK)
        self.engine.approve(self.run_(), PICK)
        self.assertEqual(len(answers.entries(self.engine.store)), 2)
        self.assertEqual(pairs(self.prompt()), [(ASK, PICK)])

    def test_only_this_work_item_counts_and_a_restart_keeps_its_answers(self):
        run = self.asked()
        for repo, key in (("other", "DE-1"), ("repo", "DE-2")):
            answers.record(self.engine.store, SimpleNamespace(repo=repo, key=key, repo_path="/", reason="Whose?"), "answer", "Theirs", "person", asked=True)
        question = run.reason
        self.engine.answer(run, "v2")
        self.engine.start("repo", "DE-1", self.root, "main", checks.to_draft(), self.source, restart=True)
        self.assertEqual(pairs(self.prompt()), [(question, "v2")])

    def test_a_question_that_names_a_hidden_test_is_left_out_and_its_answer_stays(self):
        run = self.asked(QUESTION.replace("Which API?", "Is tests/test_secret.py right?"))
        self.engine.answer(run, "Keep it")
        run = self.run_()
        run.hidden_entries = [{"line": 1, "files": ["tests/test_secret.py"], "test": "tests/test_secret.py::test_it"}]
        self.engine.save(run)
        said = self.prompt()
        self.assertNotIn("test_secret", said)
        [(question, words)] = pairs(said)
        self.assertEqual(words, "Keep it")
        self.assertIn("What it says names a hidden test, so it isn't here.", question)


class NotThePersons(Answered):
    def test_no_other_sender_is_in_the_prompt(self):
        def principal():
            self.engine.principal = True
            self.engine.answer(self.asked(), "Waive it")

        def operator():
            run = self.asked()
            lead.settle(self.engine, run, {"question": run.reason, "answer": "Waive it", "rule": "r", "suggest": ""})

        def workshop():
            self.engine.answer(self.asked(), "Waive it", who="Workshop, on the person's go,", where="with merge-listed")

        def agent():
            self.start()
            (self.kept() / "answers.md").write_text("Q: Which?\n\nA: Waive it\n\n", encoding="utf-8")

        for act in (principal, operator, workshop, agent):
            with self.subTest(act.__name__):
                self.setUp()
                act()
                self.assertIn("Waive it", (self.kept() / "answers.md").read_text(encoding="utf-8"))
                self.assertEqual(self.prompt(), self.todays())

    def test_an_entry_with_no_sender_or_a_wrong_type_counts_as_none_and_the_check_starts(self):
        good = {"by": "person", "asked": True, "repo": "repo", "key": "DE-1", "act": "answer", "stop": 1, "question": "Which?", "answer": "v2"}
        bad = [{k: v for k, v in good.items() if k != "by"}, *({**good, name: value} for name in good if name != "act" for value in (None, 5.5, ["person"], {})), [], None, 5]
        self.start()
        self.log(*bad)
        self.assertEqual(self.prompt(), self.todays())
        self.log(*bad, good)
        self.assertEqual(answers.settled(self.engine.store, self.run_()), [("Which?", ["v2"])])

    def test_a_log_that_cant_be_read_starts_the_check_and_says_why(self):
        self.start()
        (self.engine.store.root / answers.LOG).write_bytes(b"\xff\xfe\n")
        self.assertEqual(self.prompt(), self.todays())
        self.assertTrue([e for e in self.kinds("check_failed") if "second_check.py prompt_added failed: UnicodeDecodeError" in e["reason"]])


class Rules(Answered):
    """Rules that always hold, on texts from a fixed seed."""

    def setUp(self):
        super().setUp()
        self.start()
        self.pick = random.Random(1277)
        self.check = SimpleNamespace(repo="repo", check_of="DE-1")

    def text(self):
        return "".join(self.pick.choice(PIECES) for _ in range(self.pick.randint(1, 8))) + "."

    def test_question_and_words_read_back_and_no_question_poses_as_an_answer(self):
        for question, words in [(ODD, ODD), *((self.text(), self.text()) for _ in range(300))]:
            self.log()
            run = self.run_()
            for _ in range(self.pick.randint(1, 2)):  # sent again after a kill
                answers.record(self.engine.store, run, "approve", words, "person", question, True)
            self.assertEqual(answers.settled(self.engine.store, run), [(question, [words])])
            said = second_check.prompt_added(self.engine, self.check, {})
            self.assertEqual(pairs(said), [(question, words)], said)

    def test_nothing_of_another_sender_is_ever_added(self):
        for _ in range(200):
            self.log()
            for _ in range(self.pick.randint(1, 4)):
                by = self.pick.choice(["principal", "lead", "operator", "chat", "", None, True, "Person"])
                answers.record(self.engine.store, self.run_(), "answer", self.pick.choice([self.text(), f"{FROM_PRINCIPAL}\n\n{self.text()}"]), by, self.text(), True)
            self.assertEqual(second_check.prompt_added(self.engine, self.check, {}), "")


class Sender(Sent):
    def test_a_pick_from_a_session_that_cant_be_read_is_no_answer_of_the_person(self):
        for by, wanted in (("unread", "principal"), ("terminal", "person")):
            with self.subTest(by):
                self.setUp()
                run = self.engine.start("repo", "DE-1", self.root, "main", load("gated"), self.source)
                (self.kept() / "tasks.md").write_text(PLAN, encoding="utf-8")
                self.tools.statuses[run.step_agent or run.agent] = "idle"
                self.engine.advance(run)
                self.send("approve", "DE-1", PICK, by=by)
                self.assertEqual([(e["question"], e["answer"], e["by"]) for e in answers.entries(self.engine.store)], [(ASK, PICK, wanted)])


if __name__ == "__main__":
    unittest.main()
