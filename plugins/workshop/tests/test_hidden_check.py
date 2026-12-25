import isolation  # noqa: F401
import json
import random
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import hidden, lead  # noqa: E402
from workshop.engine_base import CHECK_ROOM, CHECK_TIMEOUT  # noqa: E402
from workshop.features import hidden_check  # noqa: E402
from workshop.features.note import note  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from test_engine_proof_hidden import CODE, ENTRIES, Hidden  # noqa: E402

WITH_QA = ["tasks", "acceptance-tests", "implement", "qa", "proof", "ai-review"]
LOG = "E   AssertionError: the lock never held"
PLAIN = "Done line 1, 'A locked account is refused.': its hidden test fails, with exit code 1."


class Checked(Hidden):
    writes_notes = True

    def red(self, run, *codes, log=LOG):
        """Ends each hidden test of the proof now running, red for a code of 1."""
        for at, code in enumerate(codes):
            run = self.ran(run, f"hidden-{at}", code, log)
        return run

    def twice(self, reply, first=(1, 0), second=None, **kwargs):
        """A proof that fails, a build, and a proof that fails again, with the check's reply."""
        run = self.build(self.red(self.to_proof(**kwargs), *first))
        self.tools.replies = [reply]
        return self.red(run, *(second or first))

    def calls(self):
        return [asked for asked in self.tools.asked if "two proofs of a build" in asked["prompt"]]

    def events(self, kind="hidden_checked"):
        return [e for e in self.engine.store.history() if e["type"] == kind]

    def answers(self):
        return [(e["line"], e["answer"]) for e in self.events()]

    def write_again(self, run, changed="test_lock.py", report="VERDICT: READY\n", dropped=""):
        folder = self.kept() / "hidden-tests"
        previous = hidden.earlier(folder)[-1]
        (folder / "tree" / "tests").mkdir(parents=True, exist_ok=True)
        for path in (previous / "tree" / "tests").iterdir():
            text = f"def test_again():\n    assert login('sam').refused_until_reset\n" if path.name == changed else path.read_text(encoding="utf-8")
            (folder / "tree" / "tests" / path.name).write_text(text, encoding="utf-8")
        manifest = json.loads((previous / "manifest.json").read_text(encoding="utf-8"))
        if dropped:  # done line 1 gets this reason in place of a test
            manifest["lines"][0] = {"line": 1, "reason": dropped}
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return self.finish_agent(run, run.step_agent, "acceptance-tests", report)

    def saved_prompt(self, step):
        return max(self.kept().glob(f"prompt-{step}-*.md"), key=lambda path: path.stat().st_mtime_ns).read_text(encoding="utf-8")


class TwiceRed(Checked):
    def test_one_failure_gets_no_check_and_goes_to_the_builder(self):
        run = self.red(self.to_proof(), 1, 0)
        self.assertEqual((run.current["id"], self.calls(), run.hidden_failed_before), ("implement", [], ["A locked account is refused."]))

    def test_the_check_is_given_the_done_line_the_test_and_its_output_in_one_call(self):
        self.twice("1 | code | no lock\n2 | code | no lock", first=(1, 1))
        [call] = self.calls()
        self.assertEqual((call["tools"], call["timeout"]), ([], CHECK_TIMEOUT))
        for text in ("A locked account is refused.", "It stays locked.", CODE, LOG, "tests/test_lock.py::test_locks"):
            self.assertIn(text, call["prompt"])
        self.assertEqual(self.answers(), [(1, "code"), (2, "code")])

    def test_code_goes_to_the_builder_with_the_fault_beside_the_done_line(self):
        run = self.twice("1 | code | the account is never locked")
        self.assertEqual((run.current["id"], run.loops["proof"]), ("implement", 2))
        self.assertIn(f"{PLAIN} The fault is in the code: the account is never locked", self.file("proof.md"))

    def test_a_wrong_test_is_written_again_and_proof_follows_with_no_build_or_qa(self):
        run = self.to_implement(WITH_QA)
        run = self.build(run)
        run = self.ran_qa(run)
        run = self.build(self.red(run, 1, 0))
        run = self.ran_qa(run)
        def rounds(run):
            return {k: v for k, v in run.loops.items() if not k.endswith("#")}  # `#` counts agent names

        before = rounds(run), run.rounds, len(self.events("sent_to")), dict(run.rungs)
        self.tools.replies = ["1 | test | it wants more than the line"]
        run = self.red(run, 1, 0)
        self.assertEqual((run.current["id"], run.status), ("acceptance-tests", "running"))
        self.assertEqual((rounds(run), run.rounds, len(self.events("sent_to")), dict(run.rungs)), before)
        self.assertEqual((run.hidden_rewrites, run.hidden_red), (["A locked account is refused."], []))
        prompt = self.saved_prompt("acceptance-tests")
        self.assertIn("hidden-tests/rewrite.md", prompt)
        self.assertNotIn("it wants more than the line", prompt)
        said = self.file("hidden-tests/rewrite.md")
        self.assertIn("## Done line 1\n\nA locked account is refused.\n\nThe check says `test` is at fault: it wants more than the line", said)
        builds = len([p for p in self.kept().glob("prompt-implement-*.md")])
        run = self.write_again(run)
        self.assertEqual((run.current["id"], run.phase, run.hidden_rewriting), ("proof", "proof-hidden-0", []))
        self.assertEqual(len(list(self.kept().glob("prompt-implement-*.md"))), builds)

    def ran_qa(self, run):
        (self.kept() / "qa.exit").write_text("0\n", encoding="utf-8")
        (self.kept() / "qa.log").write_text("passed\n", encoding="utf-8")
        return self.engine.advance(run)

    def test_a_test_written_again_that_fails_is_checked_at_once(self):
        run = self.write_again(self.twice("1 | test setup | a bad stand-in"))
        self.tools.replies = ["1 | code | still no lock"]
        run = self.red(run, 1, 0)
        self.assertEqual((run.current["id"], run.status, self.answers()), ("implement", "running", [(1, "test setup"), (1, "code")]))

    def test_a_second_wrong_test_stops_the_run_for_the_lead_and_pass_passes_the_line(self):
        run = self.write_again(self.twice("1 | test | too much"))
        self.tools.replies = ["1 | test | still too much"]
        run = self.red(run, 1, 0)
        self.assertEqual((run.status, run.current["id"], run.reason_code), ("parked", "proof", "failed"))
        self.assertIn("Done line 1, 'A locked account is refused.'", lead.stopped(run))
        self.assertNotIn("still too much", run.reason)
        self.assertEqual(run.hidden_rewrites, ["A locked account is refused."])
        run = self.engine.accept(run)
        self.assertEqual((run.current["id"], [line["line"] for line in run.passed_lines]), ("ai-review", ["A locked account is refused."]))

    def test_send_to_the_writer_still_works_and_counts_no_rewrite(self):
        run = self.write_again(self.twice("1 | test | too much"))
        self.tools.replies = ["1 | test | still too much"]
        run = self.engine.send_to(self.red(run, 1, 0), "acceptance-tests", "Write it again.")
        self.assertEqual((run.current["id"], run.hidden_failed_before, run.hidden_rewriting, run.hidden_rewrites), ("acceptance-tests", [], [], ["A locked account is refused."]))

    def test_another_fault_of_the_same_proof_goes_to_the_builder_after_the_rewrite(self):
        run = self.build(self.red(self.to_proof(), 1, 0))
        self.tools.replies = ["1 | test | too much"]
        run = self.red(run, 1, 1)
        self.assertEqual((run.current["id"], run.hidden_owed), ("acceptance-tests", True))
        self.assertNotIn("Done line 1", self.file("proof.md"))
        run = self.write_again(run)
        self.assertEqual((run.current["id"], run.loops["proof"], run.hidden_owed), ("implement", 2, False))
        self.assertEqual([e["sender"] for e in self.events("sent_to")], ["proof", "proof"])
        self.assertIn("Done line 2, 'It stays locked.'", self.file("proof.md"))
        self.assertEqual((run.status, run.phase), ("running", "prompted"))  # in the same tick
        self.assertIn("The proof of the change didn't stand", self.saved_prompt("implement"))

    def test_the_send_back_after_a_rewrite_can_pass_the_round_cap(self):
        run = self.build(self.red(self.to_proof(), 1, 0))
        run.loops["proof"] = 99
        self.engine.save(run)
        self.tools.replies = ["1 | test | too much"]
        run = self.write_again(self.red(run, 1, 1))
        self.assertEqual((run.status, run.current["id"], run.reason_code), ("parked", "proof", "rounds"))
        self.assertEqual([line["line"] for line in self.engine.accept(run).passed_lines], ["It stays locked."])

    def test_a_passed_writer_stop_still_goes_back_to_proof(self):
        run = self.twice("1 | test | too much")
        self.write_again_blocked(run)
        run = self.engine.accept(self.engine.store.load("repo", "DE-1"))
        self.assertEqual((run.current["id"], run.hidden_rewriting), ("proof", []))

    def write_again_blocked(self, run):
        run = self.write_again(run, report="Nothing to test.\nVERDICT: BLOCKED\n")
        self.assertEqual(run.status, "parked")

    def test_a_writer_that_changes_another_test_is_told_once_and_then_stops(self):
        run = self.write_again(self.twice("1 | test | too much"), changed="test_stays.py")
        self.assertEqual((run.status, run.current["id"]), ("running", "acceptance-tests"))
        self.assertIn("Done line 2 isn't one to write again", self.tools.prompts[-1][1])
        run = self.finish_agent(run, run.step_agent, "acceptance-tests", "VERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"]), ("parked", "acceptance-tests"))

    def test_a_writer_that_repeats_the_reason_in_its_report_is_told(self):
        run = self.write_again(self.twice("1 | test | the lock never held"), report="It was wrong: the lock never held\nVERDICT: READY\n")
        self.assertEqual((run.status, run.current["id"]), ("running", "acceptance-tests"))
        self.assertIn("The report repeats a reason", self.tools.prompts[-1][1])

    def test_a_writer_whose_reason_in_the_manifest_gives_a_test_away_is_told(self):
        for reason in ("Left out, as it wants more than the line.", "test_locks wants a refusal"):
            self.setUp()
            run = self.write_again(self.twice("1 | test | it wants more than the line"), dropped=reason)
            self.assertEqual((run.status, run.current["id"]), ("running", "acceptance-tests"), reason)
            self.assertIn("The reason for done line 1", self.tools.prompts[-1][1])

    def test_a_clean_reason_in_the_manifest_of_a_rewrite_is_taken(self):
        run = self.write_again(self.twice("1 | test | too much"), dropped="No test can see this.")
        self.assertEqual(run.current["id"], "proof")

    def test_the_event_holds_the_line_and_the_answer_alone_and_stats_counts_them(self):
        self.twice("1 | code | no lock here")
        [event] = self.events()
        self.assertEqual(set(event) - {"at", "repo", "key", "type"}, {"line", "answer"})
        history = self.engine.store.history()
        self.assertEqual(hidden_check.stats_figures(history), {"hidden_checks": {"code": 1}})
        self.assertEqual(hidden_check.stats_lines(history)[1:], ["  code: 1"])

    def test_no_clear_answer_goes_to_the_builder_with_todays_words(self):
        for reply in (ToolError("claude failed: secret prompt"), "", "1 | maybe | no", "1 | test | a\n1 | code | b", "2 | test | another line"):
            self.setUp()
            run = self.twice(reply)
            self.assertEqual((run.current["id"], self.answers()), ("implement", [(1, "none")]), reply)
            self.assertIn(f"- {PLAIN}\n", self.file("proof.md"))
            self.assertNotIn("secret prompt", json.dumps(self.engine.store.history()))

    def test_the_round_cap_still_ends_a_run_with_no_clear_answer(self):
        run = self.twice("")
        for _ in range(6):
            if run.status != "running":
                break
            run = self.red(self.build(run), 1, 0)
        self.assertEqual((run.status, run.reason_code), ("parked", "rounds"))

    def test_a_missing_or_empty_log_is_said_and_a_long_one_keeps_its_end(self):
        run = self.build(self.red(self.to_proof(), 1, 1))
        self.tools.replies = [""]
        run = self.ran(run, "hidden-0", 1, "")
        self.ran(run, "hidden-1", 1, "start-of-log\n" + "x" * CHECK_ROOM + "\nend-of-log")
        [call] = self.calls()
        self.assertIn("(there is no output)", call["prompt"])
        self.assertIn("end-of-log", call["prompt"])
        self.assertNotIn("start-of-log", call["prompt"])
        self.assertLessEqual(len(call["prompt"]), CHECK_ROOM)

    def test_a_test_that_doesnt_fit_gets_no_answer(self):
        run = self.build(self.red(self.to_proof(), 1, 1))
        for folder in ("tree", "tree/tests"):
            (self.kept() / "hidden-tests" / folder).mkdir(exist_ok=True)
        big = self.kept() / "hidden-tests" / "tree" / "tests" / "test_lock.py"
        big.write_text("# padding line of a test\n" * 4000, encoding="utf-8")
        self.tools.replies = ["1 | test | a\n2 | code | b"]
        self.engine.store.save(run)
        run = self.red(run, 1, 1)
        self.assertEqual(self.answers(), [(1, "none"), (2, "code")])
        self.assertLessEqual(len(self.calls()[0]["prompt"]), CHECK_ROOM)

    def test_a_proof_that_ends_before_the_hidden_tests_keeps_the_record(self):
        run = self.red(self.to_proof(), 1, 0)
        run = self.build(run, "no table")
        self.assertEqual((run.current["id"], run.hidden_failed_before), ("implement", ["A locked account is refused."]))

    def test_a_line_passed_by_hand_gets_no_check(self):
        run = self.to_proof()
        run = self.red(run, 1, 0)
        run.passed_lines = [{"key": self.engine._line_key(run, ENTRIES[0]), "line": "A locked account is refused.", "note": ""}]
        self.engine.save(run)
        run = self.red(self.build(run), 1, 0)
        self.assertEqual((run.current["id"], self.calls()), ("ai-review", []))

    def test_a_run_saved_without_the_record_counts_its_next_red_as_the_first(self):
        run = self.build(self.red(self.to_proof(), 1, 0))
        path = self.engine.store.files(run).parent.parent / "repo--DE-1.json"
        saved = next(p for p in self.engine.store.root.rglob("*.json") if '"hidden_failed_before"' in p.read_text(encoding="utf-8")) if not path.exists() else path
        old = {k: v for k, v in json.loads(saved.read_text(encoding="utf-8")).items() if not k.startswith(("hidden_fail", "hidden_rewrit", "hidden_owed"))}
        saved.write_text(json.dumps(old), encoding="utf-8")
        run = self.red(self.engine.store.load("repo", "DE-1"), 1, 0)
        self.assertEqual((run.current["id"], self.calls()), ("implement", []))

    def test_a_tick_killed_during_the_check_makes_it_again(self):
        run = self.build(self.red(self.to_proof(), 1, 0))
        run = self.ran(run, "hidden-0", 1, LOG)
        with patch.object(self.tools, "claude", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.ran(run, "hidden-1", 0, LOG)
        self.tools.replies = ["1 | test | too much"]
        run = self.engine.advance(self.engine.store.load("repo", "DE-1"))
        self.assertEqual((len(self.calls()), run.current["id"], run.hidden_rewrites), (1, "acceptance-tests", ["A locked account is refused."]))

    def test_a_tick_killed_as_the_writer_starts_has_counted_the_rewrite(self):
        run = self.build(self.red(self.to_proof(), 1, 0))
        self.tools.replies = ["1 | test | too much"]
        run = self.ran(run, "hidden-0", 1, LOG)
        with patch.object(self.tools, "prompt", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.ran(run, "hidden-1", 0, LOG)
        saved = self.engine.store.load("repo", "DE-1")
        self.assertEqual((saved.current["id"], saved.hidden_rewrites), ("acceptance-tests", ["A locked account is refused."]))

    def test_a_note_that_changes_the_done_line_clears_the_record(self):
        run = self.twice("1 | test | too much")
        note(self.engine, ["note", "DE-1", "Refuse it for a day.", "--done-line", "1", "A locked account is refused for a day."])
        run = self.engine.store.load("repo", "DE-1")
        self.assertEqual((run.hidden_failed_before, run.hidden_rewriting, run.hidden_owed), ([], [], False))

    def test_a_reason_that_quotes_no_test_reaches_the_report(self):
        self.twice("1 | code | the lock is set and then lost on restart")
        self.assertIn("The fault is in the code: the lock is set and then lost on restart", self.file("proof.md"))


class NothingOfATestReachesTheBuilder(Checked):
    def test_no_generated_reason_that_quotes_a_test_gets_through(self):
        """A rule that always holds, over reasons built from a fixed seed."""
        run = self.build(self.red(self.to_proof(), 1, 0))
        folder = self.kept() / "hidden-tests"
        pick = random.Random(1254)
        secrets = [CODE.strip(), CODE.strip()[3:30], LOG, "E AssertionError: the lock never held", "tests/test_lock.py", "test_lock.py", "tests/test_lock.py::test_locks", "test_locks", "def test_it():"]
        words = "the build never locks account after restart".split()
        hidden.command_file(self.kept(), "proof-hidden-0", "log").write_text(f"{LOG}\n", encoding="utf-8")
        public = hidden.public_text(self.file("tasks.md"))
        for _ in range(200):
            secret = pick.choice(secrets)
            said = " ".join([*pick.sample(words, pick.randrange(4)), secret, *pick.sample(words, pick.randrange(4))])
            self.assertTrue(hidden.quotes(folder, said, run.hidden_entries, public), said)
        self.assertFalse(hidden.quotes(folder, "the build never locks the account", run.hidden_entries, public))

    def test_each_part_of_a_test_name_is_held_back_bar_folders_and_words_of_the_plan(self):
        folder = self.kept() / "hidden-tests"
        (folder / "tree" / "integration").mkdir(parents=True)
        (folder / "tree" / "integration" / "test_lock.py").write_text("class LockTest:\n", encoding="utf-8")
        for test, said in (
            ("integration/test_lock.py::test_locks[sam]", "test_locks wants a refusal"),
            ("integration/test_lock.py -k test_locks", "test_locks wants a refusal"),
            ("integration/test_lock.py::LockTest::test_locks", "LockTest wants a refusal"),
            ("integration/test_lock.py::LockTest::test_locks", "test_lock wants a refusal"),
        ):
            entries = [{"line": 1, "files": ["integration/test_lock.py"], "test": test}]
            self.assertTrue(hidden.quotes(folder, said, entries, ""), test)
            self.assertFalse(hidden.quotes(folder, "the integration is down", entries, ""), test)
        self.assertFalse(hidden.quotes(folder, "no LockTest yet", entries, "Add a `LockTest`."))

    def test_a_quoting_reason_reaches_no_report_prompt_ticket_or_event(self):
        for secret in (CODE.strip(), LOG, "tests/test_lock.py::test_locks", "test_lock.py"):
            self.setUp()
            run = self.twice(f"1 | code | it says {secret}")
            self.assertIn(f"- {PLAIN}\n", self.file("proof.md"), secret)
            texts = [self.file("proof.md"), *(path.read_text(encoding="utf-8") for path in self.kept().glob("prompt-*.md")), json.dumps(self.engine.store.history()), repr(self.source.__dict__)]
            for text in texts:
                self.assertNotIn(secret, text)


class OneRewriteEach(Checked):
    def test_no_done_line_is_written_again_twice(self):
        """A rule that always holds, over runs of answers built from a fixed seed."""
        pick = random.Random(1254)
        for turn in range(40):
            self.setUp()
            run, asked = self.to_proof(), []
            for _ in range(12):
                if run.status != "running":
                    break
                if run.current["id"] == "implement":
                    run = self.build(run)
                elif run.current["id"] == "acceptance-tests":
                    asked += run.hidden_rewriting
                    run = self.write_again(run, changed="")
                elif run.current["id"] == "proof":
                    self.tools.replies = ["\n".join(f"{n} | {pick.choice(['test', 'code', 'test setup', '?'])} | why" for n in (1, 2))]
                    run = self.red(run, pick.choice([0, 1, 1]), pick.choice([0, 1, 1]))
                else:
                    break
            self.assertEqual(len(asked), len(set(asked)), turn)
            self.assertEqual(len(run.hidden_rewrites), len(set(run.hidden_rewrites)), turn)


if __name__ == "__main__":
    unittest.main()
