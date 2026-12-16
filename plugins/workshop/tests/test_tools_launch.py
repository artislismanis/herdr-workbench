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
from workshop import cost  # noqa: E402
from workshop.pipeline import blocks  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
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
        args, settings = launch_profile(blocks()["ai-review"], WORK, skills=False)
        tools = next(a for a in args if a.startswith("--tools=")).partition("=")[2].split(",")
        self.assertIn("Edit", tools)
        self.assertEqual(args[0], "--strict-mcp-config")
        self.assertIn("--disable-slash-commands", args)
        self.assertEqual(settings["autoMemoryEnabled"], False)
        self.assertEqual(settings["env"], {"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet"})
        self.assertNotIn("permissions", settings)  # a reviewer tries a finding by changing the code for a moment

    def test_a_read_only_step_without_edit_cannot_write_in_the_checkout(self):
        args, settings = launch_profile(blocks()["tasks"], WORK, skills=True)
        self.assertNotIn("Edit", next(a for a in args if a.startswith("--tools=")).partition("=")[2].split(","))
        self.assertIn("Write", next(a for a in args if a.startswith("--tools=")).partition("=")[2].split(","))
        self.assertEqual(settings["permissions"], {"deny": [DENY]})
        self.assertNotIn("--disable-slash-commands", args)

    def test_a_builder_keeps_the_default_tools(self):
        args, settings = launch_profile(blocks()["implement"], WORK, skills=False)
        self.assertFalse(any(a.startswith("--tools") for a in args))
        self.assertIn("--strict-mcp-config", args)
        self.assertEqual((settings["autoMemoryEnabled"], "permissions" in settings), (False, False))

    def test_a_step_that_names_a_server_leaves_connectors_to_the_allowlist(self):
        args, _ = launch_profile(blocks()["implement"] | {"mcp": ["slack"]}, WORK, skills=True)
        self.assertNotIn("--strict-mcp-config", args)
        self.assertEqual(agent_settings(WORK, ["slack"])["allowedMcpServers"], [{"serverName": "slack"}])

    def test_a_step_picks_its_sub_agent_model(self):
        self.assertEqual(launch_profile({"subagent_model": "haiku"}, WORK, skills=True).settings["env"]["CLAUDE_CODE_SUBAGENT_MODEL"], "haiku")


class HiddenTests(unittest.TestCase):
    FOLDER = Path("/runs/x/hidden-tests")
    RULES = [f"Read(//runs/x/hidden-tests/**)", f"Edit(//runs/x/hidden-tests/**)", "Bash(*hidden-tests*)"]

    def start(self, step, hidden_tests, work, before=None):
        """What the agent launches with, and what a resume reads."""
        launch = launch_profile(blocks()[step], work, skills=False, hidden_tests=hidden_tests)
        with mock.patch("workshop.tools.run") as called:
            called.side_effect = lambda *a, **k: str(work / ".git") if a[0] == "git" else ""
            Tools().start_agent("a", "p1", Path("/runs/x"), work=work, launch=launch, before=before, flag=(flag := flag_file()))
        return json.loads(flag.read_text()), (work / ".claude" / "settings.local.json").read_text()

    def test_a_builder_is_refused_them_at_launch_and_on_a_resume(self):
        flag, local = self.start("implement", self.FOLDER, repo())
        for settings in (flag, json.loads(local)):
            self.assertLessEqual(set(self.RULES), set(settings["permissions"]["deny"]))

    def test_a_builders_shell_is_sandboxed_from_them_at_launch_and_on_a_resume(self):
        flag, local = self.start("implement", self.FOLDER, repo())
        for settings in (flag, json.loads(local)):
            sandbox = settings.get("sandbox", {})
            self.assertEqual((sandbox.get("enabled"), sandbox.get("failIfUnavailable"), sandbox.get("allowUnsandboxedCommands")), (True, True, False))
            self.assertEqual(sandbox["filesystem"]["denyRead"], [str(self.FOLDER)])
            self.assertNotIn("excludedCommands", sandbox)
            self.assertIn("/runs/x", sandbox["filesystem"]["allowWrite"])  # reports
            self.assertIn("github.com", sandbox["network"]["allowedDomains"])

    def test_their_writer_is_not_refused_them_even_after_a_builder(self):
        work = repo()
        _, left = self.start("implement", self.FOLDER, work)
        flag, local = self.start("acceptance-tests", None, work, before=left)
        for settings in (flag, json.loads(local)):
            deny = settings["permissions"]["deny"]
            self.assertFalse([rule for rule in deny if "hidden-tests" in rule])
            self.assertIn(f"Edit(/{work}/**)", deny)
            self.assertNotIn("sandbox", settings)

    def test_a_sandbox_of_your_own_is_kept(self):
        own = {"sandbox": {"filesystem": {"denyRead": ["~/.ssh"]}}}
        _, local = self.start("implement", None, repo(), before=json.dumps(own))
        self.assertEqual(json.loads(local)["sandbox"], own["sandbox"])

    def test_without_the_step_the_settings_are_as_they_were(self):
        flag, local = self.start("implement", None, repo())
        for settings in (flag, json.loads(local)):
            self.assertFalse([rule for rule in settings["permissions"]["deny"] if "hidden-tests" in rule])
            self.assertNotIn("sandbox", settings)
        settings = launch_profile(blocks()["implement"], WORK, skills=False).settings
        self.assertEqual({"permissions", "sandbox"} & set(settings), set())

    def test_a_handed_over_worktree_carries_no_sandbox(self):
        launch = launch_profile(blocks()["implement"], WORK, skills=False, hidden_tests=self.FOLDER)
        self.assertNotIn("sandbox", launch.handed_over().settings)

    def test_settings_that_open_the_sandbox_stop_the_agent(self):
        for opening, name in (({"excludedCommands": ["cat"]}, "excludedCommands"), ({"filesystem": {"allowRead": ["/"]}}, "allowRead"), ({"filesystem": {"disabled": True}}, "disabled"), ({"network": {"allowAllUnixSockets": True}}, "allowAllUnixSockets")):
            for theirs in (True, False):
                with self.subTest(name, theirs=theirs):
                    work, home = repo(), Path(tempfile.mkdtemp())
                    (where := home if theirs else work / ".claude").mkdir(exist_ok=True)
                    (where / "settings.json").write_text(json.dumps({"sandbox": opening}))
                    with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}):
                        with self.assertRaisesRegex(ToolError, name):
                            self.start("implement", self.FOLDER, work)
                        self.start("implement", None, work)  # without the step, they're nothing to workshop

    def test_repo_settings_that_cannot_be_read_stop_the_agent(self):
        work = repo()
        (work / ".claude").mkdir()
        (work / ".claude" / "settings.json").write_text("{")
        with self.assertRaisesRegex(ToolError, "can't be read as JSON"):
            self.start("implement", self.FOLDER, work)


class Saw(unittest.TestCase):
    def test_text_is_found_in_a_session_or_its_subagents_since_then(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": tempfile.mkdtemp()}):
            below = cost.transcripts(WORK) / "s" / "subagents"
            below.mkdir(parents=True)
            (below / "a.jsonl").write_text('{"content": "c4n4ry"}\n')
            self.assertTrue(Tools().saw(WORK, 0, "c4n4ry"))
            self.assertFalse(Tools().saw(WORK, 0, "other"))
            self.assertFalse(Tools().saw(WORK, (below / "a.jsonl").stat().st_mtime + 1, "c4n4ry"))


class Started(unittest.TestCase):
    def start(self, step, **kwargs):
        work = repo()
        launch = launch_profile(step, work, skills=False)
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
            self.assertEqual(settings["env"], {"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet", **token_env("tok")})
            self.assertIn(f"Edit(/{work}/**)", settings["permissions"]["deny"])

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
        self.assertEqual(left["env"], {"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet"})

    def test_a_gone_lead_restarted_at_handover_runs_with_the_deny_but_leaves_none(self):
        _, flag, local, work = self.start(blocks()["tasks"], handover=True)
        self.assertIn(f"Edit(/{work}/**)", flag["permissions"]["deny"])
        self.assertNotIn(f"Edit(/{work}/**)", local["permissions"]["deny"])


if __name__ == "__main__":
    unittest.main()
