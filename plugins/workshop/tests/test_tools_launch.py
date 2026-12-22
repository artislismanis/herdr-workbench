import isolation  # noqa: F401
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop import transcripts  # noqa: E402
from workshop.pipeline import blocks  # noqa: E402
from workshop.tools import Tools, agent_settings, keep_on_resume, launch_profile, token_env  # noqa: E402

WORK = Path("/w/t")
DENY = f"Edit(/{WORK}/**)"


def flag_file():
    return Path(tempfile.mkdtemp()) / "agent-settings" / "a.json"


def repo():
    work = Path(tempfile.mkdtemp())
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    return work


class Profile(unittest.TestCase):
    def test_a_review_gets_its_tools_and_nothing_else(self):
        args, settings, _ = launch_profile(blocks()["ai-review"], WORK, skills=False)
        tools = next(a for a in args if a.startswith("--tools=")).partition("=")[2].split(",")
        self.assertIn("Edit", tools)
        self.assertEqual(args[0], "--strict-mcp-config")
        self.assertIn("--disable-slash-commands", args)
        self.assertEqual(settings["autoMemoryEnabled"], False)
        self.assertEqual(settings["env"], {"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet"})
        self.assertNotIn("permissions", settings)  # a reviewer tries a finding by changing the code for a moment

    def test_a_read_only_step_without_edit_cannot_write_in_the_checkout(self):
        args, settings, _ = launch_profile(blocks()["tasks"], WORK, skills=True)
        self.assertNotIn("Edit", next(a for a in args if a.startswith("--tools=")).partition("=")[2].split(","))
        self.assertIn("Write", next(a for a in args if a.startswith("--tools=")).partition("=")[2].split(","))
        self.assertEqual(settings["permissions"], {"deny": [DENY]})
        self.assertNotIn("--disable-slash-commands", args)

    def test_a_builder_keeps_the_default_tools(self):
        args, settings, _ = launch_profile(blocks()["implement"], WORK, skills=False)
        self.assertFalse(any(a.startswith("--tools") for a in args))
        self.assertIn("--strict-mcp-config", args)
        self.assertEqual((settings["autoMemoryEnabled"], "permissions" in settings), (False, False))

    def test_a_step_that_names_a_server_leaves_connectors_to_the_allowlist(self):
        args, *_ = launch_profile(blocks()["implement"] | {"mcp": ["slack"]}, WORK, skills=True)
        self.assertNotIn("--strict-mcp-config", args)
        self.assertEqual(agent_settings(WORK, ["slack"])["allowedMcpServers"], [{"serverName": "slack"}])

    def test_a_tagged_agent_tells_telemetry_its_repo_ticket_and_step(self):
        with mock.patch("workshop.tools.claude_settings", return_value={}), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OTEL_RESOURCE_ATTRIBUTES", None)
            settings = launch_profile(blocks()["implement"], WORK, skills=False, tags={"repo": "my repo", "ticket": "DE-1", "cell": "S-low", "round": "2", "role": "run", "step": "implement"}).settings
        self.assertEqual(settings["env"]["OTEL_RESOURCE_ATTRIBUTES"], "repo=my%20repo,ticket=DE-1,cell=S-low,round=2,role=run,step=implement")

    def test_your_own_telemetry_tags_stay_ahead_of_ours(self):
        with mock.patch("workshop.tools.claude_settings", return_value={"env": {"OTEL_RESOURCE_ATTRIBUTES": "host=dev"}}):
            settings = launch_profile(blocks()["implement"], WORK, skills=False, tags={"step": "implement"}).settings
        self.assertEqual(settings["env"]["OTEL_RESOURCE_ATTRIBUTES"], "host=dev,step=implement")

    def test_an_untagged_launch_sets_no_telemetry_tags(self):
        self.assertNotIn("OTEL_RESOURCE_ATTRIBUTES", launch_profile(blocks()["implement"], WORK, skills=False).settings["env"])

    def test_a_handed_over_worktree_counts_your_session_as_self_review(self):
        with mock.patch("workshop.tools.claude_settings", return_value={}):
            launch = launch_profile(blocks()["tasks"], WORK, skills=False, tags={"repo": "r", "ticket": "DE-1", "step": "tasks"})
        self.assertEqual(launch.handed_over().settings["env"]["OTEL_RESOURCE_ATTRIBUTES"], "repo=r,ticket=DE-1,step=self-review")
        self.assertEqual(launch.settings["env"]["OTEL_RESOURCE_ATTRIBUTES"], "repo=r,ticket=DE-1,step=tasks")

    def test_prompt_suggestions_are_off_at_launch_and_in_a_handed_over_worktree(self):
        with mock.patch("workshop.tools.claude_settings", return_value={}):
            launch = launch_profile(blocks()["tasks"], WORK, skills=False)
        self.assertIs(launch.settings["promptSuggestionEnabled"], False)
        self.assertIs(launch.handed_over().settings["promptSuggestionEnabled"], False)

    def test_a_step_picks_its_sub_agent_model(self):
        self.assertEqual(launch_profile({"subagent_model": "haiku"}, WORK, skills=True).settings["env"]["CLAUDE_CODE_SUBAGENT_MODEL"], "haiku")


class HiddenTests(unittest.TestCase):
    FOLDER = Path("/runs/x/hidden-tests")
    RULES = [f"Read(//runs/x/hidden-tests/**)", f"Edit(//runs/x/hidden-tests/**)", "Bash(*hidden-tests*)"]

    def start(self, step, hidden_tests, work, before=None):
        launch = launch_profile(blocks()[step], work, skills=False, hidden_tests=hidden_tests)
        with mock.patch("workshop.tools.run") as called:
            called.side_effect = lambda *a, **k: str(work / ".git") if a[0] == "git" else ""
            Tools().start_agent("a", "p1", Path("/runs/x"), work=work, launch=launch, before=before, flag=(flag := flag_file()))
        return json.loads(flag.read_text())["permissions"]["deny"], (work / ".claude" / "settings.local.json").read_text()

    def test_a_builder_is_refused_them_at_launch_and_on_a_resume(self):
        flag, local = self.start("implement", self.FOLDER, repo())
        for deny in (flag, json.loads(local)["permissions"]["deny"]):
            self.assertLessEqual(set(self.RULES), set(deny))

    def test_their_writer_is_not_refused_them_even_after_a_builder(self):
        work = repo()
        _, left = self.start("implement", self.FOLDER, work)
        flag, local = self.start("acceptance-tests", None, work, before=left)
        for deny in (flag, json.loads(local)["permissions"]["deny"]):
            self.assertFalse([rule for rule in deny if "hidden-tests" in rule])
            self.assertIn(f"Edit(/{work}/**)", deny)

    def test_without_the_step_the_settings_are_as_they_were(self):
        flag, local = self.start("implement", None, repo())
        for deny in (flag, json.loads(local)["permissions"]["deny"]):
            self.assertFalse([rule for rule in deny if "hidden-tests" in rule])
        self.assertNotIn("permissions", launch_profile(blocks()["implement"], WORK, skills=False).settings)


class Saw(unittest.TestCase):
    def test_text_is_found_in_a_session_or_its_subagents_since_then(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tempfile.mkdtemp()}):
            below = transcripts.transcripts(WORK) / "s" / "subagents"
            below.mkdir(parents=True)
            (below / "a.jsonl").write_text('{"content": "c4n4ry"}\n')
            self.assertTrue(Tools().saw(WORK, 0, "c4n4ry"))
            self.assertFalse(Tools().saw(WORK, 0, "other"))
            self.assertFalse(Tools().saw(WORK, (below / "a.jsonl").stat().st_mtime + 1, "c4n4ry"))


OFF = "CLAUDE_CODE_DISABLE_ADVISOR_TOOL"


class Advisor(unittest.TestCase):
    """A blank advisorModel still attaches one, so only the variable turns it off."""

    def setUp(self):
        self.config = Path(tempfile.mkdtemp())
        self.yours({"advisorModel": "fable"})
        patch = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.config)})
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop(OFF, None)

    def yours(self, settings):
        (self.config / "settings.json").write_text(json.dumps(settings))

    def start(self, work=None, **kwargs):
        work = work or repo()
        launch = launch_profile(blocks()["tasks"], work, skills=False)
        with mock.patch("workshop.tools.run", side_effect=lambda *a, **k: str(work / ".git") if a[0] == "git" else ""):
            Tools("tok").start_agent("a", "p1", Path("/runs/x"), work=work, launch=launch, flag=(flag := flag_file()), **kwargs)
        return json.loads(flag.read_text()), json.loads((work / ".claude" / "settings.local.json").read_text()), work

    def test_a_step_without_one_starts_and_resumes_with_it_off(self):
        for named in ({}, {"advisor": ""}):
            for settings in self.start(**named)[:2]:
                self.assertEqual(settings["env"][OFF], "1")
                self.assertEqual(settings["env"]["CLAUDE_CODE_SUBAGENT_MODEL"], "sonnet")
                self.assertEqual(settings["env"]["GH_TOKEN"], "tok")

    def test_it_stays_off_once_handed_over(self):
        self.assertEqual(self.start(handover=True)[1]["env"][OFF], "1")

    def test_a_step_that_names_one_gets_it_even_after_a_step_without(self):
        _, left, work = self.start()
        flag, local, _ = self.start(work, advisor="opus", before=json.dumps(left))
        for settings in (flag, local):
            self.assertEqual(settings["advisorModel"], "opus")
            self.assertEqual(settings["env"][OFF], "")

    def test_your_own_off_switch_holds_for_a_step_that_names_one(self):
        self.yours({"env": {OFF: "1"}})
        for settings in self.start(advisor="opus")[:2]:
            self.assertEqual(settings["env"][OFF], "1")
        self.yours({})
        with mock.patch.dict(os.environ, {OFF: "true"}):
            os.environ.pop("CLAUDECODE", None)
            for settings in self.start(advisor="opus")[:2]:
                self.assertEqual(settings["env"][OFF], "true")

    def test_a_switch_workshop_set_in_an_agents_shell_is_not_taken_as_yours(self):
        with mock.patch.dict(os.environ, {OFF: "1", "CLAUDECODE": "1"}):
            for settings in self.start(advisor="opus")[:2]:
                self.assertEqual(settings["env"][OFF], "")


class Started(unittest.TestCase):
    def start(self, step, mark="", **kwargs):
        work = repo()
        launch = launch_profile(step, work, skills=False, mark=mark)
        with mock.patch("workshop.tools.run") as called:
            called.side_effect = lambda *a, **k: str(work / ".git") if a[0] == "git" else ""
            Tools("tok").start_agent("a", "p1", Path("/runs/x"), work=work, launch=launch, flag=(flag := flag_file()), **kwargs)
        argv = next(c.args for c in called.call_args_list if c.args[0] == "herdr")
        return argv, json.loads(flag.read_text()), json.loads((work / ".claude" / "settings.local.json").read_text()), work

    def test_flags_go_on_the_command_and_settings_in_both_files(self):
        argv, flag, local, work = self.start(blocks()["tasks"])
        self.assertTrue(any(a.startswith("--tools=") for a in argv))
        self.assertIn("--disable-slash-commands", argv)
        self.assertIn("--strict-mcp-config", argv)
        for settings in (flag, local):
            self.assertEqual(settings["autoMemoryEnabled"], False)
            self.assertEqual(settings["env"], {"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet", OFF: "1", **token_env("tok")})
            self.assertIn(f"Edit(/{work}/**)", settings["permissions"]["deny"])

    def test_the_step_mark_is_for_the_started_agent_and_never_kept(self):
        _, flag, local, _ = self.start(blocks()["evidence"], mark="/runs/x")
        self.assertEqual(flag["env"]["WORKSHOP_STEP_MARK"], "/runs/x")
        self.assertNotIn("WORKSHOP_STEP_MARK", local["env"])

    def test_a_builder_after_a_read_only_round_is_not_locked_out_of_the_code(self):
        _, _, local, work = self.start(blocks()["tasks"])
        again = json.loads(keep_on_resume(work, "", "", json.dumps(local), launch=launch_profile(blocks()["implement"], work, skills=False)))
        self.assertNotIn(f"Edit(/{work}/**)", again["permissions"]["deny"])
        self.assertEqual(again["autoMemoryEnabled"], False)

    def test_a_handover_keeps_neither_the_worktree_deny_nor_the_memory_switch(self):
        work = repo()
        launch = launch_profile(blocks()["tasks"], work, skills=False)
        left = json.loads(keep_on_resume(work, "", "", launch=launch.handed_over()))
        self.assertNotIn(f"Edit(/{work}/**)", left["permissions"]["deny"])
        self.assertNotIn("autoMemoryEnabled", left)
        self.assertEqual(left["env"], {"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet", OFF: "1"})

    def test_a_gone_lead_restarted_at_handover_runs_with_the_deny_but_leaves_none(self):
        _, flag, local, work = self.start(blocks()["tasks"], handover=True)
        self.assertIn(f"Edit(/{work}/**)", flag["permissions"]["deny"])
        self.assertNotIn(f"Edit(/{work}/**)", local["permissions"]["deny"])


if __name__ == "__main__":
    unittest.main()
