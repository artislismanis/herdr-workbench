"""A run agent is refused the workshop commands that act for the person. The Lead tab and a talk keep them."""

import isolation  # noqa: F401
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_own_folders import refused  # noqa: E402
from workshop import features, tools  # noqa: E402
from workshop.__main__ import COMMANDS  # noqa: E402
from workshop.doctor import unguarded  # noqa: E402
from workshop.pipeline import ACTING, PipelineError, expand, validate  # noqa: E402
from workshop.tools import agent_settings, keep_on_resume, launch_profile  # noqa: E402

SKILL = Path(__file__).resolve().parents[3] / "claude" / "skills" / "operate-workshop" / "SKILL.md"
# Commands that read, or that workshop's timer and the board run, or that only open something. None acts for the person.
NOT_ACTING = {"tick", "advance", "needs-you", "explain", "pr-context", "ci", "follow-up", "size", "sample", "answers", "list", "doctor", "refresh", "board", "open-board", "session-token", "acting-guard", "reset-auto", "help", "events"}
WORDINGS = (("", ""), ("uv run ", ""), ("uvx ", ""), ("pipx run ", ""), ("env X=1 ", ""), ("PYTHONPATH=. python3 -m ", ""), ("./bin/", ""), ("/usr/local/bin/", ""), ("sh -c '", "'"), ('bash -c "', '"'), ("cd /w && ", ""))
EXAMPLE = {"cause": "r/5 flaky", "finish": "", "schedule": "", "update": "", "decisions": "go 1", "digest": "no 2", "reconcile": "apply 3", "workstream": "on r/5", "follow-ups": "file 1", "focus": "--top r/5", "lead": "--fresh"}


def deny() -> list[str]:
    return agent_settings(Path("/w"), base="main")["permissions"]["deny"]


def typed(name: str) -> str:
    return f"workshop {name} {EXAMPLE.get(name, 'r/5 x')}".strip()


class Skill(unittest.TestCase):
    def test_every_command_the_skill_says_acts_is_refused_but_follow_up(self):
        line = next(l for l in SKILL.read_text().splitlines() if l.startswith("Acts for the person"))
        named = set(re.findall(r"`([a-z-]+)`", line.split(":", 1)[1]))
        self.assertEqual(named - {"follow-up", "reset-auto", "queue", "apply-edit", "decide", "ask", "hold", "note"}, set(ACTING) - {"cause", "decisions", "digest", "reconcile", "workstream", "talk", "follow-ups", "focus", "lead", "wait"})  # follow-ups, focus --top, lead --fresh and wait are the lead's, and the skill is not changed here
        for name in named - {"follow-up"}:
            self.assertTrue(refused(deny(), "Bash", typed(name)), name)

    def test_each_command_is_acting_or_not_and_a_new_one_must_be_put_in_a_list(self):
        added = features.gather("COMMANDS", COMMANDS, "__main__.py")
        reads = NOT_ACTING | {name for name, one in added.items() if one.reads}
        self.assertEqual(set(COMMANDS) - set(ACTING) - reads, set())
        self.assertEqual(set(ACTING) & reads, set())
        self.assertEqual(set(ACTING) - {*COMMANDS, *added}, set())


class Wordings(unittest.TestCase):
    def test_each_acting_command_is_refused_however_it_is_run(self):
        for name in ACTING:
            for before, after in WORDINGS:
                command = f"{before}{typed(name)}{after}"
                self.assertTrue(refused(deny(), "Bash", command), command)

    def test_what_reads_and_what_a_person_asked_for_still_runs(self):
        for command in ("workshop status --json", "workshop explain --json r/5", "workshop pr-context r/5", "workshop ci r/5", "workshop answers", "workshop decisions", "workshop digest", "workshop reconcile", "workshop follow-ups --json", "workshop cause r/5", "workshop focus", "workshop focus --json", "workshop lead", "workshop follow-up 5 /runs/r--5/follow-up.md",
                        'grep -rn "workshop approve" .', "rg 'workshop merge' docs", 'git commit -m "Deny workshop approve to run agents"'):
            self.assertEqual(refused(deny(), "Bash", command), [], command)

    def test_a_run_agent_is_refused_the_commands_on_the_list_of_decisions_and_the_lead_is_not(self):
        lead = agent_settings(prepare=False, acting=False)["permissions"]["deny"]
        for command in ("workshop decide 3 yes", "workshop ask /w/card.md", "workshop ask drop 3", "workshop focus --top r/5", "workshop focus --json --top r/5"):
            self.assertTrue(refused(deny(), "Bash", command), command)
            self.assertEqual(refused(lead, "Bash", command), [], command)

    def test_run_agents_and_workstream_leads_are_refused_a_note_and_the_lead_tab_is_not(self):
        tab = agent_settings(prepare=False, acting=False)["permissions"]["deny"]
        workstream = agent_settings(prepare=False, acting=False, changes_nothing=True)["permissions"]["deny"]
        for form in ("'x'", "'x' --stop", "'x' --no-done-line", "'x' --done-line 1 'y'", "'x' --stop --done-line 1 'y'"):
            command = f"workshop note r/5 {form}"
            with self.subTest(command):
                self.assertTrue(refused(deny(), "Bash", command) and refused(workstream, "Bash", command) and tools.refuses_acting(command))
                self.assertEqual(refused(tab, "Bash", command), [])

    def test_an_assignment_anywhere_before_an_acting_command_is_refused(self):
        starts = ("true & FOO=1", "do FOO=1", "if FOO=1", "! FOO=1", ">/dev/null FOO=1", "A[0]=1", "FOO=1 sudo", "FOO=1 exec", "FOO=1 setsid")
        for command in (*(f"{start} workshop approve r/5" for start in starts), "$(FOO=1 workshop approve r/5)", "FOO=1 sudo herdr pane run 1-2 x"):
            with self.subTest(command):
                self.assertTrue(refused(deny(), "Bash", command))
                self.assertTrue(tools.refuses_acting(command))

    def test_a_run_agent_cannot_type_into_a_pane(self):
        for command in ("herdr pane run 1-2 'workshop approve r/5'", "herdr pane send-text 1-2 hi", "herdr pane send-keys 1-2 Enter", "herdr agent prompt a hi", "uv run herdr pane run 1-2 x", "cd /w && herdr pane run 1-2 x", "sh -c 'herdr agent prompt a hi'"):
            self.assertTrue(refused(deny(), "Bash", command), command)
        for command in ("herdr pane get 1-2", "herdr pane read 1-2", "herdr agent list", "grep -rn 'herdr pane run' docs"):
            self.assertEqual(refused(deny(), "Bash", command), [], command)

    def test_a_feature_command_with_no_mark_is_refused_and_a_reading_one_runs(self):
        module = SimpleNamespace(__name__="workshop.features.odd", COMMANDS={"sta": features.Command("sta", 0, print), "status-of": features.Command("status-of", 0, print, reads=True)})
        with mock.patch.object(features, "modules", return_value=[module]):
            for name, denied in (("sta", True), ("status-of", False)):
                for before, after in WORDINGS:
                    for words in (name, f"{name} x"):
                        command = f"{before}workshop {words}{after}"
                        self.assertEqual(bool(refused(deny(), "Bash", command)), denied, command)
                        self.assertEqual(tools.refuses_acting(command), denied, command)
            self.assertTrue(refused(tools.read_only_rules(), "Bash", "workshop sta"))

    def test_an_unmarked_feature_command_is_refused_with_a_redirect_or_an_ampersand_on_it(self):
        module = SimpleNamespace(__name__="workshop.features.odd", COMMANDS={"sta": features.Command("sta", 0, print), "status-of": features.Command("status-of", 0, print, reads=True)})
        with mock.patch.object(features, "modules", return_value=[module]):
            for name, denied in (("sta", True), ("status-of", False)):
                for after in (">out", "<in", "&", "\tx"):
                    command = f"workshop {name}{after}"
                    self.assertEqual(bool(refused(deny(), "Bash", command)), denied, command)
                    self.assertEqual(tools.refuses_acting(command), denied, command)

    def test_allow_lifts_a_rule_it_holds(self):
        with mock.patch.object(tools, "AGENT_ALLOW", ["workshop approve"]):
            lifted = agent_settings(Path("/w"))["permissions"]["deny"]
        self.assertEqual(refused(lifted, "Bash", "workshop approve r/5"), [])
        self.assertTrue(refused(lifted, "Bash", "workshop merge https://x"))


class Who(unittest.TestCase):
    def test_the_lead_tab_and_a_talk_keep_every_command(self):
        for settings in (agent_settings(Path("/w"), [], prepare=False, acting=False), agent_settings(prepare=False, acting=False)):
            for name in ACTING:
                self.assertEqual(refused(settings["permissions"]["deny"], "Bash", typed(name)), [], name)
            self.assertEqual(refused(settings["permissions"]["deny"], "Bash", "herdr pane run 1-2 x"), [])

    def test_a_one_shot_call_is_refused_them(self):
        done = subprocess.CompletedProcess([], 0, json.dumps({"result": "ok", "usage": {}}), "")
        with mock.patch("workshop.tools.subprocess.run", return_value=done) as called:
            tools.Tools().claude("hi", "haiku", [])
        argv = called.call_args.args[0]
        self.assertTrue(refused(json.loads(argv[argv.index("--settings") + 1])["permissions"]["deny"], "Bash", "workshop approve r/5"))

    def test_a_resume_leaves_the_acting_commands_to_the_launch_flags(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        kept = json.loads(keep_on_resume(work, "", "", json.dumps({"permissions": {"deny": [*tools.DENY, *tools.acting_rules()]}})))
        self.assertEqual(refused(kept["permissions"]["deny"], "Bash", "uv run workshop retry r/5"), [])


class Grant(unittest.TestCase):
    STEP = {"id": "live-check", "kind": "agent", "fresh": True, "workshop_commands": ["start", "retry"]}

    def test_a_step_runs_what_it_names_and_the_next_step_is_refused_again(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        launch = launch_profile(self.STEP, work, skills=False)
        flag = agent_settings(work, grant=launch.grant)["permissions"]["deny"]
        self.assertEqual(refused(flag, "Bash", "uv run workshop start r 5"), [])
        self.assertEqual(refused(flag, "Bash", "workshop retry r/5"), [])
        self.assertTrue(refused(flag, "Bash", "workshop approve r/5"))
        later = agent_settings(work)["permissions"]["deny"]
        self.assertTrue(refused(later, "Bash", "workshop start r 5"))
        self.assertTrue(refused(later, "Bash", "workshop retry r/5"))

    def test_doctor_finds_no_gap_for_an_agent_that_holds_one(self):
        work = Path(tempfile.mkdtemp())
        launch = launch_profile(self.STEP, work, skills=False)
        held = {"permissions": {"deny": agent_settings(work, base="main", grant=launch.grant)["permissions"]["deny"]}, "autoMemoryEnabled": False}
        with mock.patch("workshop.doctor.Tools") as fake, mock.patch("workshop.doctor.token_gap", return_value=""):
            fake().launched_settings.return_value = held
            fake().local_settings.return_value = json.dumps(held)
            fake().offered_tools.return_value = []
            self.assertEqual(unguarded(work, "p", 0, "main", launch=launch), "")

    def test_a_name_that_does_not_act_fails_the_pipeline(self):
        def pipeline(commands, fresh=True):
            return validate(expand({"steps": ["tasks", "implement"], "step": {"implement": {"workshop_commands": commands, "fresh": fresh}}}, "x"))

        self.assertTrue(pipeline(["start", "retry"]))
        for bad in (["status"], ["follow-up"], ["reset-auto"], [], "start"):
            with self.assertRaises(PipelineError, msg=bad):
                pipeline(bad)

    def test_a_step_on_the_runs_own_agent_cannot_hold_one(self):
        with self.assertRaisesRegex(PipelineError, "fresh = true"):
            validate(expand({"steps": ["tasks", "implement"], "step": {"tasks": {"workshop_commands": ["start"]}}}, "x"))


if __name__ == "__main__":
    unittest.main()
