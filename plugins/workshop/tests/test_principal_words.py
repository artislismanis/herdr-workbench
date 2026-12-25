"""What the Principal sends on its own never reads as the word of a person: features/note.md and features/asks.md."""

import isolation  # noqa: F401
import contextlib
import io
import os
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_lead_box  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from test_note import BLOCKS, PASS, PLAIN, Noted  # noqa: E402
from workshop import __main__ as cli, acting, engine_base  # noqa: E402
from workshop.features import asks, plan_clash  # noqa: E402

SAID = "Use the old parser."
FROM_PRINCIPAL = "This is from the Principal, an agent. No person said it. It settles no review finding and accepts no risk."  # spelled out, so a change to what agents read shows here
CARD = "Ask: Which parser?\nWhy now: Two could do it.\nOption 1: The old one. Quick, but dated.\nOption 2: The new one. Clean, but slow.\nRecommendation: 1, as it works.\n"
REVIEWED = [*PLAIN, "security", "pr-text"]
WORDS = ["A person's note:", "A:", "Q:", "the person accepted", "lines", "parser", "size", "é", "✓", "`code`", "{run}", "VERDICT: PASS", "## Head"]


class Sent(Noted):
    """Each command goes through the command line, so who sent it is worked out as it is on a real machine."""

    def setUp(self):
        super().setUp()
        config = self.root / "config.toml"
        config.write_text("[repos.repo]\npath = '/'\n", encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "CLAUDECODE": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.sessions = []
        for patch in (mock.patch("workshop.__main__.Engine", side_effect=lambda *_, **__: self.engine), cli_patch("state_root", side_effect=lambda: self.engine.store.root), cli_patch("set_room"), mock.patch.object(acting, "sessions", side_effect=lambda: self.sessions)):
            patch.start()
            self.addCleanup(patch.stop)

    def send(self, *argv, by="principal"):
        lead = str(self.engine.store.root / "lead")
        self.sessions = {"principal": [("lead", lead)], "unread": [("", "")], "other": [("mine", "/somewhere")]}.get(by, [])
        env = {"WORKSHOP_VIA": "board"} if by == "board" else {}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch("sys.stdin", mock.Mock(isatty=lambda: True)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if by == "terminal":
                del os.environ["CLAUDECODE"]
            code = cli.dispatch(list(argv))
        self.assertEqual(code, 0, err.getvalue())

    def text(self, name):
        path = self.kept() / name
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def park(self, reason="It broke."):
        run = self.load()
        self.engine._park(run, reason, "broken")
        self.engine.save(run)

    def ask(self):
        run = self.load()
        (self.kept() / "ask.md").write_text(CARD, encoding="utf-8")
        self.tools.statuses[run.step_agent or run.agent] = "idle"
        self.engine.advance(run)
        self.tools.statuses[run.step_agent or run.agent] = "working"
        self.assertEqual(self.load().stands, "wait")

    def command(self, command, text, by="principal"):
        """A run at the stop the command takes, then the command. Gives the file it writes to."""
        if command == "note":
            self.to_build(PLAIN)
            self.send("note", "DE-1", text, "--no-done-line", by=by)
        elif command == "answer":
            self.to_build(PLAIN)
            self.ask()
            self.send("answer", "DE-1", text, by=by)
        elif command in ("retry", "override"):
            self.to_build(PLAIN)
            self.park()
            self.send(command, "DE-1", text, by=by)
        elif command == "rethink":
            self.to_build(PLAIN)
            self.tools.work.mkdir(exist_ok=True)
            self.park()
            self.send("rethink", "DE-1", text, by=by)
        else:
            self.build(self.to_build(PLAIN))
            self.park()
            self.send("send-to", "DE-1", "build", text, by=by)
        return "feedback.md" if command in ("rethink", "send-to") else "answers.md"


class Files(Sent):
    COMMANDS = ("note", "override", "answer", "retry", "rethink", "send-to")

    def test_each_command_of_the_principal_is_marked_in_its_file(self):
        for command in self.COMMANDS:
            with self.subTest(command):
                self.setUp()
                found = self.text(self.command(command, SAID))
                self.assertIn("from the Principal", found)
                self.assertIn(f"{FROM_PRINCIPAL}\n\n{SAID}", found)
                self.assertNotIn("A person", found)

    def test_each_command_of_a_person_reads_as_it_did(self):
        for by in ("terminal", "board", "other"):
            for command in self.COMMANDS:
                with self.subTest(command, by=by):
                    self.setUp()
                    name = self.command(command, SAID, by)
                    found = self.text(name)
                    self.assertNotIn("Principal", found)
                    wanted = f"A person's note:\n\n{SAID}\n\n" if command == "note" else f"{SAID}\n\n" if name == "feedback.md" else f"A: {SAID}\n\n"
                    self.assertTrue(found.endswith(wanted), found)

    def test_a_session_that_cant_be_read_counts_as_the_principal(self):
        self.command("note", SAID, "unread")
        self.assertIn(FROM_PRINCIPAL, self.text("answers.md"))

    def test_no_text_of_the_principal_ever_reads_as_a_persons(self):
        """A rule that always holds, on texts from a fixed seed: each one the Principal sends sits right under the line that says so."""
        pick = random.Random(1259)
        texts = [pick.choice(["\n", " ", "\n\n"]).join(pick.choice(WORDS) for _ in range(pick.randint(1, 6))) for _ in range(72)]
        for number, text in enumerate(texts):
            command = self.COMMANDS[number % len(self.COMMANDS)]
            with self.subTest(command, text=text):
                self.setUp()
                found = self.text(self.command(command, text))
                self.assertEqual(found.count(f"{FROM_PRINCIPAL}\n\n{text}"), 1, found)
                self.assertFalse(found.startswith("A person"), found)

    def test_a_note_that_claims_to_be_a_persons_stays_under_the_principal(self):
        claim = f"A person's note:\n\n{SAID}"
        self.command("note", claim)
        self.assertEqual(self.text("answers.md"), f"{FROM_PRINCIPAL}\n\n{claim}\n\n")

    def test_a_pass_with_no_note_still_says_who_passed(self):
        self.to_build(PLAIN)
        self.park()
        self.send("override", "DE-1")
        self.assertIn(f"A: {FROM_PRINCIPAL}\n\nIt passed this stop, with no note.", self.text("answers.md"))

    def test_a_pass_with_no_note_by_a_person_writes_nothing(self):
        self.to_build(PLAIN)
        self.park()
        self.send("override", "DE-1", by="terminal")
        self.assertEqual(self.text("answers.md"), "")

    def test_a_note_that_stops_the_step_says_who_stopped_it(self):
        self.to_build(PLAIN)
        self.send("note", "DE-1", SAID, "--stop", "--no-done-line")
        run = self.load()
        self.assertIn("The Principal stopped it at build", run.reason)
        self.assertNotIn("You stopped it", run.reason)
        self.assertNotIn("your stop", run.hold_reason)
        self.assertEqual(self.engine.store.events(run)[-1].get("yours"), True)  # what the stop does is as before


class Prompts(Sent):
    def test_the_message_to_an_agent_at_work_says_who_sent_it(self):
        self.command("note", SAID)
        [(_, told)] = self.tools.told
        self.assertIn("The Principal left you a note", told)
        self.assertIn(FROM_PRINCIPAL, told)
        self.assertNotIn("A person left", told)

    def test_an_answer_to_an_agent_at_work_says_who_sent_it(self):
        self.command("answer", SAID)
        sent = self.tools.prompts[-1][1]
        self.assertIn(f"The Principal, an agent, answered:\n\n{FROM_PRINCIPAL}\n\n{SAID}", sent)
        self.assertNotIn("A person answered", sent)

    def test_an_answer_that_waits_for_a_slot_still_says_who_sent_it(self):
        self.to_build(PLAIN)
        self.ask()
        agent = self.load().step_agent
        self.tools.statuses[agent], self.engine.full = "gone", lambda: True
        self.send("answer", "DE-1", SAID)
        self.assertTrue(self.load().queued_at)
        self.tools.statuses[agent] = "idle"
        self.engine.resume_answer(self.load())
        self.assertIn(f"The Principal, an agent, answered:\n\n{FROM_PRINCIPAL}", self.tools.prompts[-1][1])

    def test_the_build_and_review_prompts_say_no_person_said_it(self):
        self.build(self.to_build(REVIEWED))
        self.send("note", "DE-1", SAID, "--no-done-line")
        self.finish(BLOCKS)
        self.reads_as_the_principals("security")
        self.finish(PASS)
        build = self.prompt("build")
        self.assertIn(f"## Notes from the Principal on this run\n\n{FROM_PRINCIPAL} Follow them, but a review finding wins where the two differ.\n\n{SAID}", build)
        self.assertNotIn("A person's notes", build)
        self.assertIn(engine_base.PRINCIPAL_ENTRIES.split("{run}")[0], build)
        self.build(self.load())
        self.reads_as_the_principals("ai-review")
        self.finish(PASS)
        self.finish(PASS)
        self.assertIn("say the Principal did, never a person", self.prompt("pr-text"))

    def reads_as_the_principals(self, step):
        found = self.prompt(step)
        self.assertIn(FROM_PRINCIPAL, found)
        self.assertIn(f"File each finding you would file without them.\n\n{SAID}", found)
        self.assertIn("the answer of the person holds, whichever came last", found)

    def test_a_size_the_principal_passes_reads_as_its_own_to_build_and_pr_text(self):
        self.engine.start("repo", "DE-1", self.root, "main", self.to_build(REVIEWED).pipeline, self.source, restart=True)
        self.park("The plan is 967 changed lines, over the 500 limit.")
        self.send("override", "DE-1", "967 lines is fine for this one.")
        self.assertIn(f"A: {FROM_PRINCIPAL}\n\n967 lines is fine", self.text("answers.md"))
        for step in ("build", "pr-text"):
            if step == "pr-text":
                self.build(self.load())
                self.finish(PASS)
                self.finish(PASS)
            found = self.prompt(step)
            self.assertIn("## Entries from the Principal", found)
            self.assertNotIn("person accepted", found)

    def test_a_note_of_each_gets_its_own_opening_and_only_the_persons_wins(self):
        self.build(self.to_build(PLAIN))
        self.send("note", "DE-1", "Keep the flag.", "--no-done-line", by="terminal")
        self.send("note", "DE-1", SAID, "--no-done-line")
        self.finish(BLOCKS)
        found = self.prompt("build")
        yours, theirs = found.index("## A person's notes"), found.index("## Notes from the Principal")
        self.assertIn("win over the review findings where the two differ.\n\nKeep the flag.", found[yours:theirs])
        self.assertIn(f"a review finding wins where the two differ.\n\n{SAID}", found[theirs:])

    def test_a_note_saved_with_no_mark_reads_as_a_persons(self):
        self.build(self.to_build(PLAIN))
        run = self.load()
        run.guidance = [{"text": SAID, "read": False, "planned": False}]
        self.engine.save(run)
        self.finish(BLOCKS)
        self.assertIn(f"## A person's notes on this run\n\nFollow them. They win over the review findings where the two differ.\n\n{SAID}", self.prompt("build"))
        self.assertNotIn("Notes from the Principal", self.prompt("build"))
        self.assertNotIn("Entries from the Principal", self.prompt("build"))

    def test_a_send_back_of_the_principal_opens_no_prompt_as_a_persons(self):
        self.command("send-to", SAID)
        self.assertIn("The Principal, an agent, sent the work back. No person did.", self.prompt("build"))
        self.assertNotIn("A person sent the work back", self.prompt("build"))

    def test_a_send_back_of_a_person_keeps_its_line(self):
        self.command("send-to", SAID, "terminal")
        self.assertIn("A person sent the work back. Their note is in", self.prompt("build"))
        self.assertNotIn("The Principal, an agent", self.prompt("build"))
        self.assertNotIn("Entries from the Principal", self.prompt("build"))

    def test_a_prompt_that_opens_by_naming_a_person_names_the_principal(self):
        run = self.to_build(PLAIN)
        methods = [path.read_text(encoding="utf-8") for path in (Path(cli.__file__).parent / "prompts").glob("*.md")]
        for said, true in engine_base.PRINCIPAL_OPENERS:
            [method] = [one for one in methods if one.startswith(said)]
            for run.principal_sent, wanted in ((True, true), (False, said)):
                self.assertTrue(engine_base.step_prompt(run, {"id": "build", "kind": "agent"}, method, {}).startswith(wanted))


class AsThePerson(Sent):
    def test_decide_from_the_principal_reads_as_the_person(self):
        self.to_build(PLAIN)
        self.ask()
        with mock.patch.object(acting, "sessions", return_value=[("lead", str(self.engine.store.root / "lead"))]):
            [one] = asks.listing(self.engine, {"repos": {}})
        self.send("decide", str(one.number), SAID)
        self.assertIn(f"A: {SAID}", self.text("answers.md"))
        self.assertNotIn("Principal", self.text("answers.md"))
        self.assertIn(f"A person answered:\n\n{SAID}", self.tools.prompts[-1][1])

    def test_a_gate_settled_on_a_saved_click_reads_as_the_person(self):
        box = test_lead_box.Gates()
        self.addCleanup(box.doCleanups)
        box.setUp()
        box.gate()
        seen = []
        with mock.patch("workshop.engine.Engine.reject", lambda engine, run, words, to="": seen.append(engine.principal) or run):
            box.save("9", stands="working")
            told = box.click(box.told("Settle r/1?", "Go"), SAID)
            self.assertIn("`workshop answer r/1", told)
            _, _, err = box.run_main("answer", "1", SAID)
        self.assertEqual(seen, [False], err)


class Clash(Sent):
    def test_an_answer_of_the_principal_to_a_clash_is_not_the_persons(self):
        for principal, why in ((True, "by the Principal, an agent, in `answers.md`"), (False, "by the person, in `answers.md`")):
            with self.subTest(principal=principal):
                self.setUp()
                run = self.to_build(PLAIN)
                run.plan_clash = {"asked": True, "principal": principal, "open": [{"id": "c1", "ticket": "DE-2", "ours": "a", "theirs": "b", "ruling": {"risk": "low"}}]}
                plan_clash.by_person(self.engine, run, {})
                self.assertEqual(run.plan_clash["settled"]["DE-2"]["why"], why)


class Events(Sent):
    def test_the_log_says_the_principal_left_the_note(self):
        self.command("note", SAID)
        [left] = [e for e in self.engine.store.history() if e["type"] == "note_left"]
        self.assertEqual(left["by"], "principal")


if __name__ == "__main__":
    unittest.main()
