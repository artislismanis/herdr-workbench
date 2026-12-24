"""`[lead] remote_control = true` starts the Lead tab with Remote Control on. No other agent gets the flag."""

import isolation  # noqa: F401
import random
import shlex
import string
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_cli  # noqa: E402
import test_lead_fresh_chat  # noqa: E402
import test_workstream_lead  # noqa: E402
from test_lead_fresh_chat import MADE, OPEN, SPACES  # noqa: E402

from workshop import workstream_lead  # noqa: E402
from workshop.tools import HANDED_ON, Launch, Tools, handover  # noqa: E402

FLAG = "--remote-control"
ON = [FLAG, "Lead"]


class LeadTab(unittest.TestCase):
    setUp, write, open = test_lead_fresh_chat.Tab.setUp, test_lead_fresh_chat.Tab.write, test_lead_fresh_chat.Tab.open

    def forms(self, **asked):
        """What is typed after the settings for an older chat, a handover, a restart from one and a new chat."""
        older = self.open(**asked)[0]
        self.write("One.")
        handed = self.open(**asked)[0]
        self.write("Two.")
        fresh = self.open(OPEN, fresh=True, **asked)[0]
        for talk in self.home.rglob("*.jsonl"):
            talk.unlink()
        return older, handed, fresh, self.open(**asked)[0]

    def expected(self, *flag):
        name, prompt = ["--name", "Lead", *flag], HANDED_ON.format(handover())
        return [*name, "--continue"], [*name, prompt], [*name, prompt], name

    def test_on_each_form_of_the_command_has_the_flag_with_the_name_of_the_tab(self):
        self.assertEqual(self.forms(remote_control=True), self.expected(*ON))

    def test_off_or_left_out_the_command_stays_as_it_is(self):
        for asked in ({}, {"remote_control": False}):
            with self.subTest(asked):
                self.setUp()
                self.assertEqual(self.forms(**asked), self.expected())

    def test_a_session_with_another_name_keeps_the_name_of_the_tab_on_the_phone(self):
        self.assertEqual(self.open(name="Team lead", remote_control=True)[0], ["--name", "Team lead", *ON, "--continue"])


class Setting(unittest.TestCase):
    setUp, run_main = test_cli.Cli.setUp, test_cli.Cli.run_main

    def test_lead_and_lead_fresh_pass_the_setting(self):
        for text, on in (("", False), ("[lead]\nremote_control = false\n", False), ("[lead]\nremote_control = true\n", True)):
            for argv in (("lead",), ("lead", "--fresh")):
                with self.subTest(text=text, argv=argv), mock.patch.object(Tools, "open_lead") as opened:
                    self.config.write_text(f"{text}[repos]\n", encoding="utf-8")
                    self.assertEqual(self.run_main(*argv), (0, ""))
                    self.assertIs(opened.call_args.kwargs["remote_control"], on)

    def test_doctor_refuses_a_value_that_is_not_true_or_false(self):
        for value, ok in (("true", True), ("false", True), ('"true"', False), ("1", False), ("[]", False)):
            with self.subTest(value), test_cli.cli_patch("doctor", return_value=[]):
                self.config.write_text(f"[lead]\nremote_control = {value}\n[repos]\n", encoding="utf-8")
                code, err = self.run_main("doctor", "--no-launch")
                self.assertEqual(code, 0 if ok else 1, err)
                self.assertEqual("lead.remote_control must be true or false" in err, not ok)


class Others(test_workstream_lead.Lead):
    def test_a_workstream_lead_opened_with_the_setting_on_has_no_flag(self):
        self.on()
        self.engine.tools.open_workstream_lead = Tools().open_workstream_lead
        with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, MADE]), mock.patch("workshop.tools.run") as called:
            workstream_lead.open_session(self.engine, test_workstream_lead.CFG | {"lead": {"remote_control": True}}, "DE-1")
        self.assertEqual(shlex.split(called.call_args.args[4])[3:], ["--name", f"Lead {self.name}"])

    def test_property_no_start_but_the_lead_tab_has_the_flag(self):
        made = random.Random(1213)

        def word():
            return "".join(made.choices(string.ascii_letters + string.digits + " '\";$-", k=made.randint(1, 20)))

        for case in range(50):
            with tempfile.TemporaryDirectory() as folder, self.subTest(case=case):
                home, tools, launch = Path(folder), Tools(), Launch([], {"env": {}})
                model, effort, read_only = made.choice(("", "opus", "sonnet")), made.choice(("", "low", "high")), made.random() < 0.5
                starts = {
                    "workstream lead": lambda: tools.open_workstream_lead(home / "lead" / "w", word(), [], made.choice((None, [word()])), word()),
                    "step agent": lambda: tools.start_agent(word(), "p1", home / "run", model=model, effort=effort, launch=launch, flag=home / "flags" / "f.json", read_only=read_only),
                    "talk": lambda: tools.talk("p1", home, word()),
                    "reviewer": lambda: tools.start_reviewer(home, home / "checkout", model or "opus", effort, "main", [], launch, 60, []),
                }
                for name, start in starts.items():
                    with mock.patch.object(Tools, "open_board"), mock.patch("workshop.tools.run_json", side_effect=[SPACES, MADE]), mock.patch("workshop.tools.pushes.guard_pushes"), mock.patch("workshop.tools.run") as typed, mock.patch.object(Tools, "start_command") as command:
                        start()
                    calls = [call.args for call in (*typed.call_args_list, *command.call_args_list)]
                    self.assertTrue(any("claude" in str(call) for call in calls), name)
                    self.assertNotIn(FLAG, str(calls), name)


if __name__ == "__main__":
    unittest.main()
