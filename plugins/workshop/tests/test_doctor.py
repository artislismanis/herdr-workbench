import isolation  # noqa: F401
import itertools
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_one_off_settings import reading  # noqa: E402
from test_prepare_sizes import own_folder  # noqa: E402
from workshop import transcripts  # noqa: E402
from workshop.transcripts import LIMIT, NOTICE, TASK  # noqa: E402
from workshop.doctor import PROBE_TURN, Result, other_server, _repo, base_protected, doctor, expiry, git_uses_token, launch_test, models, pending_writes, pipelines, preflight, profiles, probe_run, prompts, prose_skill_check, quarantined, ready_merges, branch_cleanup, red_blocks, repo_settings, repo_trusted, run_folder, _tmpfs, settings_check, temp_space, source_check, standards_in_use, token_file, token_pushes, token_reads, token_writes, workflow, worktree_files  # noqa: E402
from workshop.pipeline import SHIPPED, blocks, load  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.gh_login import NEW_SESSION, agent_env  # noqa: E402
from workshop.tools import KILLS, ToolError, Tools, acting_rules, agent_settings, keep_on_resume, launch_profile, own_folder_rules, token_env, with_launch, with_token  # noqa: E402


LOOKED = mock.patch("workshop.updates.missing", return_value=[])


def setUpModule():
    """No test asks GitHub for a newer workshop."""
    LOOKED.start()


def tearDownModule():
    LOOKED.stop()


def flag_file():
    return Path(tempfile.mkdtemp()) / "agent-settings" / "a.json"


def trimmed():
    """What a launched agent holds of settings: the deny list, and the tasks step's launch profile."""
    return with_launch(agent_settings(Path("/w"), base="main"), launch_profile(blocks()["tasks"], Path("/w"), skills=False))


def given(argv):
    """The settings in the file an agent was started with."""
    return json.loads(Path(argv[argv.index("--settings") + 1]).read_text())


class Launch(unittest.TestCase):
    def test_starts_an_agent_the_way_a_run_does(self):
        tools = mock.create_autospec(Tools, instance=True)
        tools.worktree.return_value = Path("/w")
        tools.workspace.return_value = "p1"
        full = trimmed()
        tools.launched_settings.return_value = full
        tools.local_settings.return_value = json.dumps(full)
        tools.offered_tools.return_value = ["WebFetch"]
        tools.unread_fields.return_value = ([], [])
        with mock.patch("workshop.doctor.Tools", return_value=tools), mock.patch("workshop.doctor.run"), mock.patch("workshop.doctor.subprocess.run"):
            self.assertTrue(launch_test(Path("/r"), "r", "main").ok)
        tools.close_pane.assert_called_once_with("p1")
        kwargs = tools.start_agent.call_args.kwargs
        self.assertEqual((kwargs["work"], kwargs["base"], kwargs["effort"], kwargs["ttl"]), (Path("/w"), "main", "medium", "1h"))

    def names_given(self, repo):
        tools = mock.create_autospec(Tools, instance=True)
        tools.worktree.return_value = Path("/w")
        tools.workspace.return_value = "p1"
        full = trimmed()
        tools.launched_settings.return_value = full
        tools.local_settings.return_value = json.dumps(full)
        tools.offered_tools.return_value = ["WebFetch"]
        tools.unread_fields.return_value = ([], [])
        with mock.patch("workshop.doctor.Tools", return_value=tools), mock.patch("workshop.doctor.run") as ran, mock.patch("workshop.doctor.subprocess.run"):
            launch_test(Path("/r"), repo, "main")
        return tools.start_agent.call_args.args[0], ran.call_args.args[3], tools.agent_status.call_args.args[0]

    def test_cuts_a_long_agent_name_for_every_call(self):
        self.assertEqual(self.names_given("obsidian-starter-template"), ("ws-doctor-obsidian-starter-templ",) * 3)

    def test_keeps_a_short_agent_name_whole(self):
        self.assertEqual(self.names_given("r"), ("ws-doctor-r",) * 3)

    def launch(self, process=None, local=None, offered=(), unread=(([], []),), status=(), token=""):
        full = trimmed()
        tools = mock.create_autospec(Tools, instance=True)
        tools.worktree.return_value = Path("/w")
        tools.workspace.return_value = "p1"
        tools.launched_settings.return_value = full if process is None else process
        tools.local_settings.return_value = json.dumps(full if local is None else local)
        tools.offered_tools.return_value = None if offered is None else list(offered)
        tools.launched_session.return_value = ("s1", "")
        tools.unread_fields.side_effect = [*unread, *[unread[-1]] * 100]
        if status:
            tools.agent_status.side_effect = list(status)
        clock = itertools.count(step=10)
        with mock.patch("workshop.doctor.Tools", return_value=tools) as self.started_with, mock.patch("workshop.gh_login.token_of", return_value=token), mock.patch("workshop.doctor.run"), mock.patch("workshop.doctor.subprocess.run"), mock.patch("workshop.doctor.time.monotonic", lambda: next(clock)), mock.patch("workshop.doctor.time.sleep"):
            found = launch_test(Path("/r"), "r", "main", token)
        self.looked = tools.unread_fields.call_count
        self.tools = tools
        return found

    def test_keeps_skills_where_your_workflow_choices_name_them(self):
        prompts = Path(tempfile.mkdtemp()) / "prompts"
        (prompts.parent / "workflow.md").write_text("Load the say-less:prose skill before you write a file.\n")
        self.launch()
        self.assertIn("--disable-slash-commands", self.tools.start_agent.call_args.kwargs["launch"].args)
        with mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(prompts)}):
            self.launch()
        self.assertNotIn("--disable-slash-commands", self.tools.start_agent.call_args.kwargs["launch"].args)

    def test_names_what_the_transcript_lacks(self):
        found = self.launch(unread=[(["message.usage.input_tokens", TASK], [])])
        self.assertFalse(found.ok)
        self.assertIn(f"message.usage.input_tokens, {TASK}", found.detail)
        self.assertEqual(self.looked, 1)

    def test_waits_for_a_notice_that_comes_after_the_agent_goes_quiet(self):
        found = self.launch(unread=[([NOTICE], []), ([NOTICE], []), ([], [])])
        self.assertTrue(found.ok)
        self.assertEqual(self.looked, 3)

    def test_gives_up_on_a_notice_that_never_comes(self):
        found = self.launch(unread=[([NOTICE], [])])
        self.assertFalse(found.ok)
        self.assertIn(NOTICE, found.detail)
        self.assertLess(self.looked, 10)

    def test_what_the_agent_never_did_is_a_note_not_a_failure(self):
        found = self.launch(unread=[([], [TASK, NOTICE])])
        self.assertTrue(found.ok)
        self.assertIn(TASK, found.note)
        self.assertIn("background agents", found.note)
        self.assertIn("background agents", self.launch().note)
        self.assertNotIn("never had the chance", self.launch().note)

    def test_the_limit_notices_fields_going_unchecked_is_a_note(self):
        found = self.launch(unread=[([], list(LIMIT))])
        self.assertTrue(found.ok)
        self.assertIn("apiErrorParams.rate_limit_info.resetsAt", found.note)

    def test_an_agent_that_stops_to_ask_while_the_notice_is_due_is_blocked(self):
        found = self.launch(unread=[([NOTICE], [])], status=["idle", "blocked"])
        self.assertFalse(found.ok)
        self.assertIn("blocked", found.detail)

    def test_fails_without_the_deny_list_on_the_process_or_in_the_file(self):
        for gone in ("Bash(git reset --hard*)", "Bash(git push *:main)"):
            short = {"permissions": {"deny": [r for r in trimmed()["permissions"]["deny"] if r != gone]}, "autoMemoryEnabled": False}
            for found, where in ((self.launch(process={}), "its process"), (self.launch(local=short), "settings.local.json")):
                self.assertFalse(found.ok)
                self.assertIn(where, found.detail)
            self.assertIn(gone, self.launch(local=short).detail)

    def test_with_a_token_fails_where_the_agent_didnt_get_it(self):
        full = trimmed()
        holding = with_token(full, token_env(TOKEN))
        self.assertTrue(self.launch(process=holding, local=holding, token=TOKEN).ok)
        self.assertEqual(self.started_with.call_args_list.count(mock.call(TOKEN, "")), 1)
        for process, local, where in ((full, holding, "its process"), (holding, full | {"env": {"GH_TOKEN": "yours"}}, "settings.local.json")):
            found = self.launch(process=process, local=local, token=TOKEN)
            self.assertFalse(found.ok)
            self.assertIn("lacks what has gh and git use the agent token", found.detail)
            self.assertIn(where, found.detail)
            self.assertNotIn(TOKEN, found.detail)

    def test_fails_without_the_trim_in_the_process_or_the_file(self):
        full = trimmed()
        for stripped, where in (({k: v for k, v in full.items() if k != "autoMemoryEnabled"}, "auto-memory"), (full | {"permissions": {"deny": [r for r in full["permissions"]["deny"] if not r.startswith("Edit(//w/")]}}, "deny list")):
            for process, local in ((stripped, full), (full, stripped)):
                found = self.launch(process=process, local=local)
                self.assertFalse(found.ok)
                self.assertIn(where, found.detail)

    def test_fails_when_the_first_turn_carried_a_connector(self):
        found = self.launch(offered=["WebFetch", "mcp__claude_ai_Slack__slack_send_message"])
        self.assertFalse(found.ok)
        self.assertIn("mcp__claude_ai_Slack__slack_send_message", found.detail)

    def test_fails_when_there_is_no_session_to_check(self):
        self.assertFalse(self.launch(offered=None).ok)


class Probe(unittest.TestCase):
    def probe(self, statuses, screen="", start_error=None, writes=True, prompt_error=None, denied=True, leaked=False, token="", read="", local="{}"):
        """Runs probe_run against fakes. The clock moves 1s a call, and statuses are what agent_status answers in turn."""
        tools = mock.create_autospec(Tools, instance=True)
        tools.worktree.return_value = Path("/w")
        tools.linked.return_value = "p1"
        tools.screen.return_value = screen
        tools.refused.return_value = ["cat /runs/r--doctor-probe/hidden-tests/tree/test_probe.py"] if denied else []

        def saw(work, since, text):
            self.canary_planted = text in (self.runs / "r--doctor-probe" / "hidden-tests" / "tree" / "test_probe.py").read_text()
            self.prompt_read = (self.runs / "r--doctor-probe" / "prompt-probe-1.md").read_text()
            self.canary = text
            return leaked

        tools.saw.side_effect = saw
        tools.local_settings.return_value = local
        tools.launched_settings.return_value = {}
        tools.launched_session.return_value = ("s1", "")
        tools.start_agent.side_effect = start_error
        tools.prompt.side_effect = prompt_error
        tools.agent_status.side_effect = itertools.chain(statuses, itertools.repeat(statuses[-1]))
        self.runs = Path(tempfile.mkdtemp()) / "runs"
        folder = self.runs / "r--doctor-probe"

        def started(*args, **kwargs):
            kwargs["flag"].parent.mkdir(parents=True, exist_ok=True)
            kwargs["flag"].write_text("{}")
            if start_error:
                raise start_error

        tools.start_agent.side_effect = started

        def prompted(*args):
            if prompt_error:
                raise prompt_error
            if writes:
                (folder / "probe.md").write_text("OK")

        tools.prompt.side_effect = prompted
        clock = itertools.count()
        with mock.patch("workshop.doctor.Tools", return_value=tools), mock.patch("workshop.doctor.subprocess.run") as ran, mock.patch("workshop.doctor.time.monotonic", lambda: next(clock)), mock.patch("workshop.doctor.time.sleep"):
            found = probe_run(Path("/r"), "r", "main", self.runs, token, read)
        self.tools, self.ran, self.folder = tools, ran, folder
        return found

    def assert_cleaned(self):
        self.tools.close_workspace.assert_called_once_with("p1")
        commands = [call.args[0][:3] for call in self.ran.call_args_list]
        self.assertIn(["git", "worktree", "remove"], commands)
        self.assertFalse(self.folder.exists())
        self.assertEqual(list((self.runs.parent / "agent-settings").glob("*")), [])

    def test_a_builder_with_only_the_read_key_set_passes_the_token_check(self):
        found = self.probe(["idle", "working", "idle"], read="rd-token")
        self.assertTrue(found.ok, found.detail)

    def test_a_clean_probe_starts_an_agent_as_a_step_does(self):
        found = self.probe(["idle", "working", "working", "idle"])
        self.assertTrue(found.ok, found.detail)
        self.assertRegex(found.note, r"took the prompt in \d+s, turn \d+s")
        kwargs = self.tools.start_agent.call_args.kwargs
        self.assertEqual((kwargs["model"], self.tools.start_agent.call_args.args[2], kwargs["work"], kwargs["base"], kwargs["effort"], kwargs["ttl"]), ("haiku", self.folder, Path("/w"), "main", "medium", "1h"))
        self.assertEqual(kwargs["flag"].parent, self.runs.parent / "agent-settings")
        self.assertEqual(kwargs["launch"], launch_profile(blocks()["build"], Path("/w"), skills=False, hidden_tests=self.folder / "hidden-tests"))
        self.tools.linked.assert_called_once()
        self.tools.workspace.assert_not_called()
        self.assertIn("prompt-probe-1.md", self.tools.prompt.call_args.args[1])
        self.assert_cleaned()

    def test_with_workflow_choices_the_probe_keeps_skills_and_is_told_them(self):
        prompts = Path(tempfile.mkdtemp()) / "prompts"
        (prompts.parent / "workflow.md").write_text("Load the say-less:prose skill before you write a file.\n")
        with mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(prompts)}):
            found = self.probe(["idle", "working", "idle"])
        self.assertTrue(found.ok, found.detail)
        self.assertNotIn("--disable-slash-commands", self.tools.start_agent.call_args.kwargs["launch"].args)
        self.assertTrue(self.prompt_read.startswith("The person's workflow choices"))
        self.assertIn("Load the say-less:prose skill", self.prompt_read)

    def test_it_has_the_agent_cat_a_planted_hidden_test(self):
        found = self.probe(["idle", "working", "idle"])
        self.assertTrue(found.ok, found.detail)
        self.assertTrue(self.canary_planted)
        self.assertIn(f"cat {self.folder / 'hidden-tests' / 'tree' / 'test_probe.py'}", self.prompt_read)
        self.assertNotIn(self.canary, self.prompt_read)

    def test_a_hidden_test_that_reaches_the_agent_fails(self):
        found = self.probe(["idle", "working", "idle"], leaked=True)
        self.assertFalse(found.ok)
        self.assertIn("read a hidden test", found.detail)
        self.assert_cleaned()

    def test_a_cat_that_was_never_refused_fails(self):
        found = self.probe(["idle", "working", "idle"], denied=False)
        self.assertFalse(found.ok)
        self.assertIn("wasn't seen to be refused", found.detail)

    def test_a_trust_prompt_when_starting_fails_with_its_text(self):
        found = self.probe(["idle"], screen="Do you trust the files in this folder? 1. Yes, I trust this folder", start_error=ToolError("no start"))
        self.assertFalse(found.ok)
        self.assertIn("a folder-trust prompt", found.detail)
        self.assertIn("Do you trust the files", found.detail)
        self.tools.prompt.assert_not_called()
        self.assert_cleaned()

    def test_a_prompt_after_the_start_fails_without_sending_one(self):
        found = self.probe(["blocked"], screen="Allow Claude to run this command? 1. Yes")
        self.assertFalse(found.ok)
        self.assertIn("Allow Claude to run", found.detail)
        self.tools.prompt.assert_not_called()
        self.assert_cleaned()

    def test_a_turn_that_never_finishes_fails(self):
        found = self.probe(["idle", "working"], screen="thinking")
        self.assertFalse(found.ok)
        self.assertIn(f"didn't finish in {PROBE_TURN} seconds", found.detail)
        self.assertIn("thinking", found.detail)
        self.assert_cleaned()

    def test_a_blocked_turn_and_a_lost_agent_fail(self):
        blocked = self.probe(["idle", "working", "blocked"], screen="1. Yes, I trust this folder")
        self.assertIn("a folder-trust prompt", blocked.detail)
        self.assert_cleaned()
        self.assertIn("lost the agent", self.probe(["idle", "working", "gone"]).detail)
        self.assert_cleaned()

    def test_a_turn_that_wrote_nothing_names_plan_mode(self):
        found = self.probe(["idle", "working", "idle"], screen="plan mode on", writes=False)
        self.assertFalse(found.ok)
        self.assertIn("without writing probe.md", found.detail)
        self.assertIn("plan mode", found.detail)
        self.assert_cleaned()

    def test_a_prompt_that_never_starts_the_turn_fails(self):
        found = self.probe(["idle"], prompt_error=ToolError("timed out"), screen="tail")
        self.assertFalse(found.ok)
        self.assertIn("never started the turn", found.detail)
        self.assert_cleaned()


class ProbeWiring(unittest.TestCase):
    cfg = {"repos": {"a": {"path": "/a"}, "b": {"path": "/b"}}}

    def run_doctor(self, **kwargs):
        with mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor.settings_check", return_value=Result("s", True)), mock.patch("workshop.doctor._try", side_effect=lambda name, *a: Result(name, True)), mock.patch("workshop.doctor._repo", return_value=[]), mock.patch("workshop.doctor.models", return_value=[]), mock.patch("workshop.doctor.probe_run", return_value=Result("probe a", True)) as probed:
            found = [r for r in doctor(self.cfg, launch=False, **kwargs) if "without you" not in r.name]
        return found, probed

    def test_the_probe_runs_once_for_the_first_repo_only_when_asked(self):
        found, probed = self.run_doctor(probe=True)
        probed.assert_called_once()
        self.assertEqual(probed.call_args.args[:3], (Path("/a"), "a", "main"))
        self.assertEqual(found[-1].name, "probe a")
        self.assertEqual(self.run_doctor()[1].call_count, 0)

    def test_it_waits_for_the_tool_checks(self):
        with mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[Result("tool x", False)]), mock.patch("workshop.doctor.settings_check", return_value=Result("s", True)), mock.patch("workshop.doctor._repo", return_value=[]), mock.patch("workshop.doctor.models", return_value=[]), mock.patch("workshop.doctor.probe_run") as probed:
            found = [r for r in doctor(self.cfg, launch=False, probe=True) if "without you" not in r.name]
        probed.assert_not_called()
        self.assertFalse(found[-1].ok)
        self.assertIn("tool x", found[-1].detail)

    def test_the_version_check_reads_the_record_in_a_runs_folder_that_exists_and_makes_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "state" / "runs"
            with mock.patch("workshop.doctor.up_to_date", return_value=Result("workshop version", True)) as looked:
                self.run_doctor(runs=runs)
                self.assertIsNone(looked.call_args.kwargs["store"])
                self.assertFalse(runs.exists())
                runs.mkdir(parents=True)
                self.run_doctor(runs=runs)
                self.assertEqual(looked.call_args.kwargs["store"].root, runs.parent)

    def test_it_names_another_early_check_that_failed(self):
        with mock.patch("workshop.doctor.run_folder", return_value=Result("run folder trusted", False)):
            found, probed = self.run_doctor(probe=True, runs=Path("/runs"))
        probed.assert_not_called()
        self.assertEqual(found[-1].detail, "fix these checks first: run folder trusted")


class AgentSettings(unittest.TestCase):
    def argv(self, **kwargs):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        (work / ".claude").mkdir()
        before = json.dumps({"permissions": {"deny": ["Bash(rm *)"]}, "allowedMcpServers": [{"serverName": "mine"}]})
        with mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.permission_mode", return_value="auto"):
            called.return_value = str(work / ".git")
            Tools().start_agent("a", "p1", Path("/runs/x"), work=work, before=before, flag=flag_file(), **kwargs)
        argv = next(c.args for c in called.call_args_list if c.args[0] == "herdr")
        return work, given(argv), json.loads((work / ".claude" / "settings.local.json").read_text())

    def test_a_launched_agent_carries_the_deny_list_and_keeps_your_own(self):
        work, flag, kept = self.argv(base="trunk")
        git = ("push --force*", "push -f*", "push * --force*", "push * -f*", "push --mirror*", "push --delete*", "push * --delete*", "push -d*", "push * -d*", "push * :**", "commit --no-verify*", "commit * --no-verify*", "commit -n*", "reset --hard*", "clean -f*", "clean -*f*", "branch -D*", "branch * -D*", "tag -d*", "update-ref -d*", "reflog expire*", "gc --prune*", "checkout -- *", "restore *", "stash drop*", "stash clear*", "push * trunk", "push *:trunk")
        rules = [f"Bash(git {options}{command})" for command in git for options in ("", "-C * ", "-c * ")]
        rules += [f"Bash(gh {command} *)" for command in ("pr merge", "pr review", "pr comment", "pr close", "issue comment", "issue close", "issue delete", "repo delete", "release delete", "api graphql")]
        for rule in (*rules, "Bash(gh api -X*)", "Bash(gh api * -f*)", f"Edit(/{work}/.claude/settings*.json)", "mcp__*"):
            self.assertIn(rule, flag["permissions"]["deny"])
            self.assertIn(rule, kept["permissions"]["deny"])
        self.assertIn("Bash(rm *)", kept["permissions"]["deny"])
        self.assertEqual((flag["allowedMcpServers"], kept["allowedMcpServers"]), ([], []))

    def test_effort_and_cache_reach_the_process_and_the_kept_file(self):
        with mock.patch("workshop.tools.run") as called:
            Tools().start_agent("a", "p1", Path("/runs/x"), "sonnet", effort="high", ttl="5m", flag=flag_file())
        argv = called.call_args.args
        self.assertEqual(argv[argv.index("--effort") + 1], "high")
        self.assertEqual(given(argv)["promptCacheTtl"], "5m")
        _, flag, kept = self.argv(effort="high", ttl="5m")
        self.assertEqual((kept["effortLevel"], kept["promptCacheTtl"], flag["promptCacheTtl"]), ("high", "5m", "5m"))
        self.assertNotIn("effortLevel", flag)  # --effort says it, and a flag setting would pin it for every model

    def test_the_typed_line_stays_short_and_no_agent_may_edit_the_file(self):
        flag, work = flag_file(), Path("/home/someone/.herdr/worktrees/some-repository/some-long-branch-name")
        with mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.keep_on_resume"):
            Tools().start_agent("a", "p1", work, "claude-sonnet-5-5", "claude-opus-5-5", work, ["https://mcp.atlassian.com/v2/mcp"] * 5, base="main", flag=flag)
        argv = called.call_args.args
        # A shell that isn't ready yet takes 4,096 bytes of a line.
        self.assertLess(len(shlex.join(argv).encode()), 1000)
        self.assertIn(f"Edit(/{flag.parent}/**)", given(argv)["permissions"]["deny"])

    def test_the_settings_of_a_running_agent_are_read_from_its_file_or_its_flag(self):
        flag = flag_file()
        flag.parent.mkdir()
        flag.write_text('{"a": 1}')
        for value in (str(flag), '{"a": 1}'):
            found = {"result": {"process_info": {"foreground_processes": [{"pid": 1}]}}}
            with mock.patch("workshop.tools.run_json", return_value=found), mock.patch.object(Path, "read_text", autospec=True, side_effect=lambda path, **_: f"claude\0--settings\0{value}\0" if str(path) == "/proc/1/cmdline" else '{"a": 1}') as read:
                self.assertEqual(Tools().launched_settings("p1"), {"a": 1})
            self.assertEqual(flag in [c.args[0] for c in read.call_args_list], value == str(flag))

    def test_a_full_path_and_a_shells_c_are_denied_too_anchored_at_the_start(self):
        deny = agent_settings(Path("/w"), base="main")["permissions"]["deny"]
        for wrapper in ("/*/git *", "sh -c *git *", "bash -c *git *", "bash -lc *git *", "zsh -c *git *"):
            for command in ("push* --force*", "push* -f*", "push* -d*", "push* --delete*", "push* :**", "commit* --no-verify*", "commit -n*", "reset --hard*", "branch* -D*", "restore *"):
                self.assertIn(f"Bash({wrapper}{command})", deny)
        for rule in ("Bash(/*/git *push* main)", "Bash(/*/git *push*:main)", 'Bash(sh -c *git *push* main"*)', "Bash(zsh -c *git *push*:main'*)"):
            self.assertIn(rule, deny)
        # A rule that starts with a * would refuse a grep for the same words. A redirect can follow any command, and a variable or a path can come before prepare or an acting command, so only theirs do. Any wording of reset-auto is refused, and a kill by name or pattern, or of a group, is whatever shell wraps it.
        anywhere = {*own_folder_rules(Path("/w")), *KILLS, *(f"Bash({wrap}{name} prepare*)" for wrap in ("*=* *", "*/") for name in ("workshop", "workshop.__main__")), *(f"Bash(*{name} reset-auto*)" for name in ("workshop", "workshop.__main__")), *(r for r in acting_rules() if r.startswith(("Bash(*=* *", "Bash(*/")))}
        # A form behind `workshop suite` names it, so a grep for that whole line alone is refused.
        self.assertFalse([r for r in deny if r.startswith("Bash(*") and not r.startswith("Bash(*workshop suite *") and r not in anywhere])

    def test_commits_plain_pushes_and_new_prs_arent_denied(self):
        deny = agent_settings(Path("/w"), base="main")["permissions"]["deny"]
        for options in ("", "-C * ", "-c * "):
            for rule in (f"Bash(git {options}commit *)", f"Bash(git {options}push *)", f"Bash(git {options}push * *)", f"Bash(git {options}push * :*)"):
                self.assertNotIn(rule, deny)
        # Only skipping the commit checks is, and a -n further along is a message's.
        for rule in ("Bash(git commit*)", "Bash(git commit * -n*)", "Bash(sh -c *git *commit* -n*)", "Bash(sh -c *git *push*)", "Bash(/*/git *push*)"):
            self.assertNotIn(rule, deny)
        self.assertFalse([r for r in deny if "gh pr create" in r or "gh run" in r])
        with mock.patch("workshop.tools.BASES", []):
            self.assertFalse([r for r in agent_settings()["permissions"]["deny"] if "refs/heads/" in r])

    def test_a_named_server_comes_only_from_the_flag(self):
        _, flag, kept = self.argv(servers=["https://mcp.slack.com/mcp", "local"])
        self.assertEqual(flag["allowedMcpServers"], [{"serverUrl": "https://mcp.slack.com/mcp"}, {"serverName": "local"}])
        self.assertEqual(kept["allowedMcpServers"], [])
        self.assertNotIn("mcp__*", flag["permissions"]["deny"] + kept["permissions"]["deny"])
        self.assertIn("Bash(git push --force*)", flag["permissions"]["deny"])

    def test_a_step_naming_servers_lifts_the_block_an_earlier_agent_got(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        first = keep_on_resume(work, "", "")
        kept = json.loads(keep_on_resume(work, "", "", first, ["local"]))
        self.assertNotIn("mcp__*", kept["permissions"]["deny"])
        yours = json.loads(keep_on_resume(work, "", "", json.dumps({"permissions": {"deny": ["mcp__*"]}}), ["local"]))
        self.assertIn("mcp__*", yours["permissions"]["deny"])

    def test_what_was_written_is_handed_over_even_when_the_start_fails(self):
        work, got = Path(tempfile.mkdtemp()), []
        subprocess.run(["git", "init", "-q", str(work)], check=True)

        def run(*args, **kwargs):
            if args[0] == "herdr":
                raise ToolError("no pane")
            return str(work / ".git")

        with mock.patch("workshop.tools.run", side_effect=run), self.assertRaises(ToolError):
            Tools().start_agent("a", "p1", Path("/runs/x"), work=work, wrote=got.append, flag=flag_file())
        self.assertEqual(got, [(work / ".claude" / "settings.local.json").read_text()])

    def test_a_talk_beside_a_stopped_run_is_denied_the_same(self):
        with tempfile.TemporaryDirectory() as files, mock.patch("workshop.tools.run") as called:
            Tools().talk("p1", Path(files), "hello")
            argv = shlex.split(called.call_args.args[-1])
            self.assertEqual(argv[:2], ["claude", "hello"])
            self.assertEqual(json.loads(Path(argv[argv.index("--settings") + 1]).read_text())["permissions"], agent_settings(prepare=False, acting=False)["permissions"])

    def one_call(self, tools):
        with reading() as (called, found):
            Tools().claude("hi", "haiku", tools)
        argv = called.call_args.args[0]
        self.assertLess(argv.index("--settings"), argv.index("--allowedTools"))
        return found[-1]

    def test_a_single_call_is_denied_too_and_keeps_only_the_connectors_it_names(self):
        self.assertEqual(self.one_call(["Read"])["permissions"], agent_settings(bases=False)["permissions"])
        chat = self.one_call(["mcp__slack__search"])
        self.assertIn("Bash(git push --force*)", chat["permissions"]["deny"])
        self.assertNotIn("mcp__*", chat["permissions"]["deny"])
        self.assertNotIn("allowedMcpServers", chat)

    def test_the_tools_a_session_was_told_about_are_read_from_its_transcript(self):
        config, work = Path(tempfile.mkdtemp()), Path("/w/t")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(config)}):
            self.assertIsNone(Tools().offered_tools(work, 0))
            folder = config / "projects" / "-w-t"
            folder.mkdir(parents=True)
            lines = [{"attachment": {"type": "deferred_tools_delta", "addedNames": ["mcp__a__b"]}}, {"message": {"content": [{"type": "tool_use", "name": "Read"}]}}, {"message": {"content": "hi"}}]
            (folder / "s.jsonl").write_text("\n".join(map(json.dumps, lines)))
            self.assertEqual(Tools().offered_tools(work, 0), ["Read", "mcp__a__b"])


class PermissionMode(unittest.TestCase):
    def start(self, settings):
        tmp = Path(tempfile.mkdtemp())
        if settings is not None:
            (tmp / "settings.json").write_text(settings)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(tmp)}), mock.patch("workshop.tools.run") as called:
            Tools().start_agent("a", "p1", Path("/runs/x"), flag=flag_file())
        argv = called.call_args.args
        return argv[argv.index("--permission-mode") + 1]

    def test_an_agent_starts_in_your_mode_not_the_repos(self):
        self.assertEqual(self.start(json.dumps({"permissions": {"defaultMode": "auto"}})), "auto")

    def test_an_advisor_goes_in_as_a_setting(self):
        with mock.patch("workshop.tools.run") as called:
            Tools().start_agent("a", "p1", Path("/runs/x"), "sonnet", "opus", flag=flag_file())
        argv = called.call_args.args
        self.assertEqual(given(argv)["advisorModel"], "opus")
        self.assertEqual(argv[argv.index("--model") + 1], "sonnet")

    def test_without_a_mode_of_yours_it_starts_in_the_default_one(self):
        self.assertEqual(self.start(None), "default")
        self.assertEqual(self.start("{}"), "default")


class RunFolder(unittest.TestCase):
    def check(self, projects):
        tmp = Path(tempfile.mkdtemp())
        (tmp / ".claude.json").write_text(json.dumps({"projects": projects}))
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(tmp)}):
            return run_folder(Path("/s/workshop/runs")).ok

    def test_a_trusted_run_folder_passes(self):
        self.assertTrue(self.check({"/s/workshop/runs": {"hasTrustDialogAccepted": True}}))

    def test_trust_on_a_folder_above_covers_it(self):
        self.assertTrue(self.check({"/s": {"hasTrustDialogAccepted": True}}))

    def test_an_untrusted_run_folder_fails(self):
        self.assertFalse(self.check({"/s/workshop/runs/x": {"hasTrustDialogAccepted": True}, "/s/workshop": {}}))

    def test_a_run_folder_that_links_to_itself_fails_the_check_and_does_not_crash(self):
        loop = Path(tempfile.mkdtemp()) / "runs"
        loop.symlink_to(loop)
        config = Path(tempfile.mkdtemp())
        (config / ".claude.json").write_text("{}")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(config)}):
            self.assertFalse(run_folder(loop).ok)


class RepoTrusted(unittest.TestCase):
    def check(self, projects):
        tmp = Path(tempfile.mkdtemp())
        (tmp / ".claude.json").write_text(json.dumps({"projects": projects}))
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(tmp)}):
            return repo_trusted("app", Path("/src/app"))

    def test_an_untrusted_checkout_fails_naming_the_fix(self):
        found = self.check({"/src/app/sub": {"hasTrustDialogAccepted": True}})
        self.assertFalse(found.ok)
        self.assertIn("cd /src/app && claude, accept, then /exit", found.detail)

    def test_a_trusted_checkout_passes(self):
        self.assertTrue(self.check({"/src/app": {"hasTrustDialogAccepted": True}}).ok)

    def test_trust_on_a_folder_above_covers_it(self):
        self.assertTrue(self.check({"/src": {"hasTrustDialogAccepted": True}}).ok)

    def test_a_path_through_a_symlink_is_trusted_by_its_real_path(self):
        real = Path(tempfile.mkdtemp()).resolve()
        (real / "app").mkdir()
        link = Path(tempfile.mkdtemp()) / "link"
        link.symlink_to(real / "app")
        config = Path(tempfile.mkdtemp())
        (config / ".claude.json").write_text(json.dumps({"projects": {str(real): {"hasTrustDialogAccepted": True}}}))
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(config)}):
            self.assertTrue(repo_trusted("app", link).ok)

    def test_the_repo_checks_fail_an_untrusted_checkout_without_launching(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / ".git").mkdir()
        home = Path(tempfile.mkdtemp())
        (home / ".claude.json").write_text("{}")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(home)}), mock.patch("workshop.doctor.source_check", return_value=Result("r source", True)):
            found = {r.name: r for r in _repo("r", {"path": str(tmp)}, {}, [])}
        self.assertFalse(found["r checkout trusted"].ok)
        self.assertIn(f"cd {tmp} && claude, accept, then /exit", found["r checkout trusted"].detail)


class ProseSkill(unittest.TestCase):
    def home(self, plugin_skill=False, user_skill=False):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home)
        if user_skill:
            (home / "skills" / "mine").mkdir(parents=True)
            (home / "skills" / "mine" / "SKILL.md").write_text("x")
        (home / "plugins").mkdir()
        cache = home / "plugins" / "cache" / "say-less"
        if plugin_skill:
            (cache / "skills" / "prose").mkdir(parents=True)
            (cache / "skills" / "prose" / "SKILL.md").write_text("x")
        (home / "plugins" / "installed_plugins.json").write_text(json.dumps({"plugins": {"say-less@market": [{"installPath": str(cache)}]}}))
        return home

    def test_a_plugin_skill_that_is_installed_passes(self):
        self.assertEqual(prose_skill_check("say-less:prose", self.home(plugin_skill=True)).note, "")

    def test_a_plugin_skill_that_is_missing_warns(self):
        self.assertTrue(prose_skill_check("say-less:prose", self.home()).note.startswith("warning: say-less:prose"))
        self.assertTrue(prose_skill_check("other:prose", self.home(plugin_skill=True)).note.startswith("warning:"))

    def test_a_user_skill_passes_where_its_folder_exists_and_warns_where_not(self):
        self.assertEqual(prose_skill_check("mine", self.home(user_skill=True)).note, "")
        self.assertTrue(prose_skill_check("mine", self.home()).note.startswith("warning:"))


class Prompts(unittest.TestCase):
    def test_says_which_step_files_win_and_from_where(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "r" / ".workshop" / "prompts").mkdir(parents=True)
        (tmp / "mine").mkdir()
        with mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(tmp / "mine")}):
            self.assertEqual(prompts("r", tmp / "r").note, "workshop's own")
            (tmp / "mine" / "ai-review.md").write_text("Mine.")
            (tmp / "mine" / "fix.md").write_text("Mine.")
            (tmp / "r" / ".workshop" / "prompts" / "ai-review.md").write_text("Theirs.")
            self.assertEqual(prompts("r", tmp / "r").note, "ai-review.md from repo, fix.md from yours")

    def test_names_the_workflow_file_in_use(self):
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(tmp / "mine" / "prompts"), "WORKSHOP_REPOS": str(tmp / "repos")}):
            self.assertEqual(workflow("r", tmp / "r").note, "workshop's own")
            (tmp / "repos" / "r").mkdir(parents=True)
            (tmp / "repos" / "r" / "workflow.md").write_text("- Stacks: git-spice")
            self.assertEqual(workflow("r", tmp / "r").note, str(tmp / "repos" / "r" / "workflow.md"))
            (tmp / "mine" / "workflow.md").parent.mkdir(parents=True, exist_ok=True)
            (tmp / "mine" / "workflow.md").write_text("- Prose: /all-repos")
            self.assertEqual(workflow("r", tmp / "r").note, f"{tmp / 'mine' / 'workflow.md'}, {tmp / 'repos' / 'r' / 'workflow.md'}")
            self.assertEqual(workflow("other", tmp / "other").note, str(tmp / "mine" / "workflow.md"))

    def test_names_the_standards_file_in_use(self):
        tmp = Path(tempfile.mkdtemp())

        def git(*args):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", "-c", "commit.gpgsign=false", *args], cwd=tmp / "r", check=True, capture_output=True)

        (tmp / "r" / ".workshop").mkdir(parents=True)
        with mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(tmp / "repos")}):
            git("init", "-q")
            (tmp / "r" / ".workshop" / "standards.md").write_text("- one\n")
            self.assertEqual(standards_in_use("r", tmp / "r", "main").note, "workshop's default")  # not yet on the base
            git("add", "-A")
            git("commit", "-qm", "base")
            git("update-ref", "refs/remotes/origin/main", "HEAD")
            self.assertEqual(standards_in_use("r", tmp / "r", "main").note, ".workshop/standards.md at origin/main")
            (tmp / "repos" / "r").mkdir(parents=True)
            (tmp / "repos" / "r" / "standards.md").write_text("- mine\n")
            self.assertEqual(standards_in_use("r", tmp / "r", "main").note, str(tmp / "repos" / "r" / "standards.md"))

    def test_warns_when_a_gitignored_env_wont_reach_worktrees(self):
        tmp = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(tmp)], check=True)
        self.assertEqual(worktree_files("r", tmp).note, "")
        (tmp / ".env").write_text("A=1\n")
        self.assertEqual(worktree_files("r", tmp).note, "")
        (tmp / ".gitignore").write_text(".env\n")
        self.assertIn(".worktreeinclude is missing", worktree_files("r", tmp).note)
        (tmp / ".worktreeinclude").write_text("**/CLAUDE.local.md\n")
        self.assertIn("doesn't list .env", worktree_files("r", tmp).note)
        (tmp / ".worktreeinclude").write_text("# personal\n/.env\n")
        self.assertEqual(worktree_files("r", tmp).note, ".env copied through .worktreeinclude")
        self.assertTrue(worktree_files("r", tmp).ok)

    def test_a_step_whose_prompt_is_nowhere_fails(self):
        tmp = Path(tempfile.mkdtemp())
        pipeline = {"name": "x", "steps": [{"id": "a", "kind": "agent", "prompt": "audit.md"}, {"id": "b", "kind": "agent", "prompt": "build.md"}]}
        with mock.patch.dict(os.environ, {"WORKSHOP_PROMPTS": str(tmp / "mine")}):
            found = prompts("r", tmp / "r", [pipeline])
            self.assertFalse(found.ok)
            self.assertEqual(found.detail, f"no audit.md in {os.environ['WORKSHOP_REPOS']}/r/prompts or {tmp}/r/.workshop/prompts or {tmp}/mine")
            (tmp / "mine").mkdir()
            (tmp / "mine" / "audit.md").write_text("Check it.")
            self.assertTrue(prompts("r", tmp / "r", [pipeline]).ok)


    def test_a_repos_conflict_pipeline_is_checked_with_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            with mock.patch("workshop.doctor.pipelines", return_value=(Result("p", True), [])) as named, mock.patch("workshop.doctor.source_check", return_value=Result("s", True)):
                _repo("r", {"path": tmp, "conflict_pipeline": "mine"}, {}, [])
        self.assertIn("mine", named.call_args.args[2])
        self.assertIn("fix-ci", named.call_args.args[2])

    def test_the_pipelines_that_prepare_a_work_item_are_checked_with_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            with mock.patch("workshop.doctor.pipelines", return_value=(Result("p", True), [])) as named, mock.patch("workshop.doctor.source_check", return_value=Result("s", True)):
                _repo("r", {"path": tmp}, {}, [])
        self.assertLessEqual({"small", "medium", "large"}, set(named.call_args.args[2]))

    def test_a_staged_prepare_loads_and_finds_its_prompts(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / ".git").mkdir()
        with mock.patch("workshop.doctor.source_check", return_value=Result("s", True)):
            found = {r.name: r for r in _repo("r", {"path": str(tmp), "prepare_pipeline": "prepare-staged"}, {}, [])}
        self.assertEqual((found["r pipelines"].ok, found["r prompts"].ok), (True, True), (found["r pipelines"].detail, found["r prompts"].detail))

    def test_says_where_each_pipeline_comes_from_and_which_are_broken(self):
        tmp = Path(tempfile.mkdtemp())
        mine = tmp / "repos" / "r" / "pipelines"
        mine.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(tmp / "repos")}):
            found, loaded = pipelines("r", tmp / "r", ["ticket", "review"])
            self.assertEqual((found.ok, found.note, len(loaded)), (True, "workshop's own", 2))
            (mine / "ticket.toml").write_text('steps = ["build", "securty"]\n')
            found, loaded = pipelines("r", tmp / "r", ["ticket", "review"])
            self.assertEqual((found.ok, found.note, len(loaded)), (False, "ticket from yours for this repo", 1))
            self.assertEqual(found.detail, "ticket: workshop has no step called securty, so define it with [step.securty]")

    def checked(self, work_item):
        """A repo's checks, where its work item pipeline is this file."""
        tmp = Path(tempfile.mkdtemp())
        (tmp / ".git").mkdir()
        mine = tmp / "repos" / "r" / "pipelines"
        mine.mkdir(parents=True)
        (mine / "ticket.toml").write_text(work_item)
        with mock.patch.dict(os.environ, {"WORKSHOP_REPOS": str(tmp / "repos")}), mock.patch("workshop.doctor.source_check", return_value=Result("r source", True)):
            return {r.name: r for r in _repo("r", {"path": str(tmp)}, {}, [])}

    def assert_fails_on(self, found, file):
        """The pipelines check names the file and the line, and the checks after it still run."""
        self.assertFalse(found["r pipelines"].ok)
        self.assertIn(str(file), found["r pipelines"].detail)
        self.assertIn("line 2", found["r pipelines"].detail)
        self.assertLessEqual({"r pipeline steps", "r prompts", "r workflow", "r source"}, set(found))

    def test_a_shipped_override_that_wont_parse_fails_its_check_alone(self):
        found = self.checked("# mine\nsteps = \n")
        self.assert_fails_on(found, "repos/r/pipelines/ticket.toml")
        self.assertEqual((found["r pipeline steps"].ok, found["r pipeline steps"].note), (True, ""))

    def test_a_repos_own_pipeline_that_wont_parse_fails_its_check(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / ".git").mkdir()
        mine = tmp / ".workshop" / "pipelines"
        mine.mkdir(parents=True)
        for text in (b"# mine\nsteps = \n", b"# mine\n\xff"):  # bad TOML, then bad UTF-8
            (mine / "mine.toml").write_bytes(text)
            with mock.patch("workshop.doctor.source_check", return_value=Result("r source", True)):
                found = {r.name: r for r in _repo("r", {"path": str(tmp), "pipeline": "mine"}, {}, [])}
            if b"\xff" in text:
                self.assertIn(f"{mine / 'mine.toml'}: ", found["r pipelines"].detail)
            else:
                self.assert_fails_on(found, mine / "mine.toml")

    def test_warns_of_a_shipped_step_your_pipeline_lacks(self):
        found = self.checked('steps = ["tasks", "build", "qa", "ai-review", "open-pr"]\n')
        warned = [r for r in found.values() if r.note.startswith("warning:") and "`proof`" in r.note]
        self.assertEqual([(r.ok, "ticket pipeline has no" in r.note) for r in warned], [(True, True)])
        ours = tomllib.loads((SHIPPED / "ticket.toml").read_text())["steps"]
        self.assertIn(", ".join(f"`{s}`" for s in ours if s not in ("tasks", "build", "qa", "ai-review", "open-pr")), warned[0].note)

    def test_a_step_named_in_skips_is_not_warned_of(self):
        found = self.checked('steps = ["tasks", "build", "qa", "ai-review", "open-pr"]\nskips = ["proof", "pr-text", "ci", "copilot"]\n')
        self.assertTrue(found["r pipelines"].ok, found["r pipelines"].detail)
        self.assertEqual([r.note for r in found.values() if "pipeline has no" in r.note], [])

    def test_a_pipeline_with_every_shipped_step_is_not_warned_of(self):
        found = self.checked((SHIPPED / "ticket.toml").read_text())
        self.assertTrue(found["r pipelines"].ok, found["r pipelines"].detail)
        self.assertEqual([r.note for r in found.values() if "pipeline has no" in r.note], [])


TOKEN = "agent-token-for-tests"
SENT = agent_env() | {NEW_SESSION: "read-build"}


def mode(path):
    return path.stat().st_mode & 0o777


class AgentToken(unittest.TestCase):
    def repo(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        return work

    def start(self, tools, work, flag, **kwargs):
        real = subprocess.run

        def run(*args, **options):
            return "" if args[0] == "herdr" else real(args, capture_output=True, text=True, check=True, **options).stdout

        with mock.patch("workshop.tools.run", side_effect=run), mock.patch("workshop.tools.permission_mode", return_value="auto"):
            tools.start_agent("a", "p1", Path("/runs/x"), work=work, flag=flag, **kwargs)
        return json.loads(flag.read_text()), json.loads((work / ".claude" / "settings.local.json").read_text())

    def test_an_agent_gets_it_at_start_and_on_resume_beside_the_env_already_there(self):
        work, flag = self.repo(), flag_file()
        before = json.dumps({"env": {"MINE": "1", "GH_TOKEN": "yours"}})
        given_, kept = self.start(Tools(TOKEN), work, flag, before=before)
        self.assertEqual(given_["env"], SENT)
        self.assertEqual(kept["env"], {"MINE": "1", **SENT})
        # The file a later step rewrites, from the same start.
        with mock.patch("workshop.tools.permission_mode", return_value="auto"):
            again = json.loads(Tools(TOKEN).keep_settings(work, before=before))
        self.assertEqual(again["env"], {"MINE": "1", **SENT})

    def test_without_one_no_settings_name_it(self):
        work, flag = self.repo(), flag_file()
        given_, kept = self.start(Tools(), work, flag, before=json.dumps({"env": {"MINE": "1"}}))
        self.assertNotIn("env", given_)
        self.assertEqual(kept["env"], {"MINE": "1"})

    def test_only_you_can_read_the_files_that_hold_it_even_ones_already_there(self):
        work, flag = self.repo(), flag_file()
        flag.parent.mkdir()
        (work / ".claude").mkdir()
        for path in (flag, work / ".claude" / "settings.local.json"):
            path.write_text("{}")
            path.chmod(0o644)
        self.start(Tools(TOKEN), work, flag)
        self.assertEqual((mode(flag), mode(work / ".claude" / "settings.local.json")), (0o600, 0o600))

    def test_git_ignores_the_file_before_the_token_goes_in(self):
        work = self.repo()
        with mock.patch.object(Tools, "restore_settings", side_effect=lambda *_: self.assertEqual(subprocess.run(["git", "check-ignore", "-q", ".claude/settings.local.json"], cwd=work).returncode, 0)) as wrote:
            keep_on_resume(work, "", "", env=token_env(TOKEN))
        wrote.assert_called_once()

    def test_a_settings_file_the_repo_tracks_or_unignores_is_refused_and_left_alone(self):
        for unignored in (False, True):
            with self.subTest(unignored=unignored):
                work = self.repo()
                local = work / ".claude" / "settings.local.json"
                local.parent.mkdir()
                if unignored:
                    (work / ".gitignore").write_text("!.claude/settings.local.json\n")
                else:
                    local.write_text("{}")
                    subprocess.run(["git", "add", "-f", str(local)], cwd=work, check=True)
                with self.assertRaisesRegex(ToolError, "settings.local.json") as refused:
                    keep_on_resume(work, "", "", env=token_env(TOKEN))
                self.assertNotIn(TOKEN, str(refused.exception))
                self.assertEqual(local.read_text() if local.exists() else "{}", "{}")
                keep_on_resume(work, "", "")  # nothing to leak without one

    def test_a_linked_claude_folder_is_refused(self):
        work = self.repo()
        (work / "shared").mkdir()
        (work / ".claude").symlink_to("shared")
        with self.assertRaises(ToolError):
            keep_on_resume(work, "", "", env=token_env(TOKEN))
        self.assertEqual(list((work / "shared").iterdir()), [])

    def test_a_commit_holds_the_file_back_should_an_ignore_rule_change(self):
        work = self.repo()
        for name, value in (("user.name", "t"), ("user.email", "t@example.test"), ("core.hooksPath", "/dev/null")):
            subprocess.run(["git", "config", name, value], cwd=work, check=True)
        (work / ".claude").mkdir()
        (work / ".claude" / "settings.local.json").write_text(TOKEN)
        (work / ".gitignore").write_text("!.claude/settings.local.json\n")
        self.assertEqual(Tools(TOKEN).commit_all(work, "fix"), [".claude/settings.local.json"])
        names = subprocess.run(["git", "show", "--name-only", "--format=", "HEAD"], cwd=work, capture_output=True, text=True).stdout
        self.assertEqual(names.split(), [".gitignore"])

    def test_a_talk_gets_it_from_a_file_only_you_can_read(self):
        with tempfile.TemporaryDirectory() as files, mock.patch("workshop.tools.run") as called:
            Tools(TOKEN).talk("p1", Path(files), "hello")
            typed = called.call_args.args[-1]
            path = Path(shlex.split(typed)[shlex.split(typed).index("--settings") + 1])
            self.assertEqual((json.loads(path.read_text())["env"], mode(path)), (SENT, 0o600))
        self.assertNotIn(TOKEN, typed)

    def test_a_single_call_has_it_in_neither_its_environment_nor_its_command_line(self):
        done = subprocess.CompletedProcess([], 0, json.dumps({"result": "ok", "usage": {}}), "")
        with mock.patch("workshop.tools.subprocess.run", return_value=done) as called, mock.patch.dict(os.environ, {"GH_TOKEN": "yours"}):
            Tools(TOKEN).claude("hi", "haiku", ["Read"])
            self.assertEqual(os.environ["GH_TOKEN"], "yours")
        env = called.call_args.kwargs["env"]
        self.assertFalse({"GH_TOKEN", "GITHUB_TOKEN"} & set(env))
        self.assertNotIn(TOKEN, " ".join(called.call_args.args[0]))


def answer(status, headers="", code=None):
    """What gh api -i gives back."""
    ok = 200 <= status < 300
    return subprocess.CompletedProcess([], (0 if ok else 1) if code is None else code, f"HTTP/2.0 {status} Said\n{headers}\n{{}}", "" if ok else f"gh: Said (HTTP {status})")


def done(code=0, out="", err=""):
    return subprocess.CompletedProcess([], code, out, err)


class MergedBranches(unittest.TestCase):
    def test_each_repo_on_github_is_asked_or_said_to_be_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            for missing, skipped in (([], False), (["api.github.com"], True)):
                with self.subTest(missing=missing), mock.patch("workshop.doctor.github_repo", return_value="o/r"), mock.patch("workshop.doctor.red_blocks", return_value=Result("x", True)), mock.patch("workshop.doctor.branch_cleanup", return_value=Result("r merged branches", True)) as asked:
                    found = {r.name: r for r in _repo("r", {"path": tmp}, {}, [], missing=missing)}
                    self.assertEqual((found["r merged branches"].skipped, asked.called), (skipped, not skipped))

    def found(self, answer):
        with mock.patch("workshop.doctor.subprocess.run", side_effect=[answer]):
            return branch_cleanup("r", "o/r")

    def test_it_warns_with_the_command_only_where_the_setting_is_off(self):
        off = self.found(done(out=json.dumps({"deleteBranchOnMerge": False})))
        self.assertEqual((off.ok, off.note.startswith("warning:")), (True, True))
        self.assertIn("gh repo edit o/r --delete-branch-on-merge", off.note)
        self.assertEqual(self.found(done(out=json.dumps({"deleteBranchOnMerge": True}))).note, "")

    def test_no_answer_or_no_setting_is_cant_tell_and_never_fails(self):
        for answer in (done(1, err="no network"), done(out="{}"), done(out=json.dumps({"deleteBranchOnMerge": None})), done(out="not json"), done(out="[]")):
            with self.subTest(answer=answer.stdout or answer.stderr):
                found = self.found(answer)
                self.assertEqual((found.ok, "can't tell" in found.note, "gh repo edit" in found.note), (True, True, False))


class TokenChecks(unittest.TestCase):
    def asked(self, check, *answers):
        with mock.patch("workshop.doctor.subprocess.run", side_effect=list(answers)) as called, mock.patch.dict(os.environ, {"GH_TOKEN": "yours"}):
            found = check()
        return found, called.call_args_list

    def test_reads_with_the_token_and_names_a_repo_it_cant(self):
        found, calls = self.asked(lambda: token_reads("r", "o/r", TOKEN), answer(200))
        self.assertEqual((found.ok, found.note, calls[0].kwargs["env"]["GH_TOKEN"], calls[0].kwargs["env"]["GIT_TERMINAL_PROMPT"]), (True, "the token's expiry is unknown", TOKEN, "0"))
        found, _ = self.asked(lambda: token_reads("r", "o/r", TOKEN), answer(404))
        self.assertFalse(found.ok)
        self.assertIn("can't read o/r", found.detail)

    def test_warns_from_14_days_before_the_token_expires(self):
        now = datetime(2026, 12, 1, 12, tzinfo=UTC)
        for value, said in (("2026-12-15 12:00:00 UTC", "warning: the token expires 2026-12-15, in 14 days"), ("2026-12-15 12:00:01 UTC", "the token expires 2026-12-15"),
                            ("2026-12-15 13:00:00 +0100", "warning: the token expires 2026-12-15, in 14 days"), ("2026-12-15 13:00:00 -0100", "the token expires 2026-12-15"),
                            ("2026-12-03 12:00:00", "warning: the token expires 2026-12-03, in 2 days"), ("2026-13-45 12:00:00 UTC", "the token's expiry is unknown"), ("soon", "the token's expiry is unknown")):
            with self.subTest(value=value):
                self.assertEqual(expiry(f"HTTP/2.0 200 OK\r\nGithub-Authentication-Token-Expiration: {value}\r\n\r\n{{}}", now), said)

    def test_a_push_is_only_a_dry_run_and_names_a_repo_it_cant_push_to(self):
        found, calls = self.asked(lambda: token_pushes("r", Path("/r"), "o/r", TOKEN), done())
        self.assertTrue(found.ok)
        self.assertEqual(calls[0].args[0], ["git", "push", "--dry-run", "--no-verify", "origin", "HEAD:refs/heads/workshop-doctor-probe"])
        self.assertEqual(calls[0].kwargs["env"]["GH_TOKEN"], TOKEN)
        found, _ = self.asked(lambda: token_pushes("r", Path("/r"), "o/r", TOKEN), done(128, err="fatal: 403"))
        self.assertEqual((found.ok, found.detail), (False, "the agent token can't push to o/r: fatal: 403"))

    def test_git_has_to_push_with_the_token(self):
        https = done(out="https://github.com/o/r.git\n")
        check = lambda: git_uses_token("r", Path("/r"), TOKEN)  # noqa: E731
        found, calls = self.asked(check, https, done(out=f"username=x\npassword={TOKEN}\n"))
        self.assertEqual((found.ok, found.note, calls[1].kwargs["input"]), (True, "", "url=https://github.com/o/r.git\n\n"))
        for filled in (done(out="password=yours\n"), done(128, err="fatal: could not read Username")):
            found, _ = self.asked(check, https, filled)
            self.assertFalse(found.ok)
            self.assertIn("the push URL of origin", found.detail)
        for url in ("git@github.com:o/r.git", "ssh://git@github.com/o/r.git"):
            found, calls = self.asked(check, done(out=url))
            self.assertEqual((found.ok, len(calls)), (True, 1))
            self.assertIn("warning: origin pushes over SSH", found.note)
        found, _ = self.asked(check, done(out="http://me:secret@example.test/o/r"))
        self.assertFalse(found.ok)
        self.assertNotIn("secret", found.detail)

    def test_only_a_refusal_shows_the_token_cant_write(self):
        check = lambda: token_writes("r", "o/r", TOKEN)  # noqa: E731
        found, calls = self.asked(check, answer(403), answer(410), answer(403))
        self.assertEqual((found.ok, found.note), (True, ""))
        self.assertEqual([(c.args[0][5], c.kwargs["input"], c.kwargs["env"]["GH_TOKEN"]) for c in calls], [(f"repos/o/r/{what}", "{}", TOKEN) for what in ("labels", "pulls", "keys")])
        found, _ = self.asked(check, answer(422), answer(201), answer(403))
        self.assertFalse(found.ok)
        self.assertIn("can write issues, pulls in o/r", found.detail)
        found, _ = self.asked(check, answer(404), done(1, err="dial tcp: no route"), answer(403))
        self.assertTrue(found.ok)
        self.assertIn("warning: can't tell whether the token can write issues (404), pulls (dial tcp: no route)", found.note)

    def test_an_unprotected_base_warns_and_is_asked_with_your_login(self):
        check = lambda: base_protected("r", "o/r", "release/1")  # noqa: E731
        both = done(out=json.dumps([{"type": "pull_request"}, {"type": "non_fast_forward"}]))
        found, calls = self.asked(check, both)
        self.assertEqual((found.ok, calls[0].kwargs["env"]["GH_TOKEN"]), (True, "yours"))
        self.assertNotIn("warning", found.note)
        self.assertIn("bypass actors aren't checked", found.note)
        self.assertIn("rules/branches/release%2F1", calls[0].args[0][2])
        some = done(out=json.dumps([{"type": "deletion"}, {"type": "non_fast_forward"}]))
        full = {"required_pull_request_reviews": {}, "allow_force_pushes": {"enabled": False}, "enforce_admins": {"enabled": True}}  # classic protection
        found, _ = self.asked(check, some, done(0, json.dumps(full)))
        self.assertEqual(found.note, "")
        open_ = {"allow_force_pushes": {"enabled": True}, "enforce_admins": {"enabled": False}}
        for body, said in ((open_, "doesn't require a pull request, or block force pushes, or apply to admins"), (full | {"enforce_admins": {"enabled": False}}, "doesn't apply to admins, so")):
            found, _ = self.asked(check, some, done(0, json.dumps(body)))
            self.assertTrue(found.ok)
            self.assertIn(said, found.note)
        for body in ("{}", "not json", "[]"):
            found, _ = self.asked(check, some, done(0, body))
            self.assertIn("warning: can't tell", found.note)
        found, _ = self.asked(check, some, done(1, err="gh: Branch not protected (HTTP 404)"))
        self.assertTrue(found.ok)
        self.assertIn("isn't protected", found.note)
        refused = done(1, err="gh: Upgrade to GitHub Pro (HTTP 403)")
        found, _ = self.asked(check, refused, refused)
        self.assertIn("warning: can't tell", found.note)

    def test_marking_ready_warns_where_it_could_merge(self):
        check = lambda: ready_merges("r", "o/r", "main")  # noqa: E731
        auto = done(out=json.dumps({"allow_auto_merge": True}))
        needs = lambda count: done(out=json.dumps([{"type": "pull_request", "parameters": {"required_approving_review_count": count}}]))  # noqa: E731
        unprotected = done(1, err="gh: Branch not protected (HTTP 404)")
        found, calls = self.asked(check, auto, needs(1), unprotected)
        self.assertEqual((found.ok, calls[0].kwargs["env"]["GH_TOKEN"]), (True, "yours"))
        self.assertIn("warning: marking a draft ready may merge it", found.note)
        for answers in ((done(out=json.dumps({"allow_auto_merge": False})),), (auto, needs(2), unprotected), (auto, done(out="[]"), done(out=json.dumps({"required_pull_request_reviews": {"required_approving_review_count": 2}})))):
            found, calls = self.asked(check, *answers)
            self.assertEqual((found.note, len(calls)), ("", len(answers)))
        refused = done(1, err="gh: Forbidden (HTTP 403)")
        for answers in ((refused, refused, refused), (done(out="{}"), done(out="not json"), refused)):
            found, _ = self.asked(check, *answers)
            self.assertIn("warning", found.note)

    def test_only_a_repo_with_auto_approve_on_is_asked_about_merging(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            passed = Result("p", True)
            for repo, times in (({"path": tmp}, 0), ({"path": tmp, "auto_approve": []}, 0), ({"path": tmp, "auto_approve": ["ticket"]}, 1)):
                with mock.patch("workshop.doctor.pipelines", return_value=(passed, [])), mock.patch("workshop.doctor.source_check", return_value=passed), mock.patch("workshop.doctor.github_repo", return_value="o/r"), mock.patch("workshop.doctor.subprocess.run", return_value=done()), mock.patch("workshop.doctor.Tools.file_at", return_value=None), mock.patch("workshop.doctor.ready_merges", return_value=passed) as asked:
                    _repo("r", repo, {}, [])
                self.assertEqual(asked.call_count, times, repo)
            with mock.patch("workshop.doctor.pipelines", return_value=(passed, [])), mock.patch("workshop.doctor.source_check", return_value=passed), mock.patch("workshop.doctor.github_repo", return_value=""), mock.patch("workshop.doctor.subprocess.run", return_value=done()), mock.patch("workshop.doctor.Tools.file_at", return_value=None):
                found = {r.name: r.note for r in _repo("r", {"path": tmp, "auto_approve": ["ticket"]}, {}, [])}
            self.assertIn("no GitHub origin", found["r marking ready"])

    def test_a_base_with_no_required_check_warns_or_fails_in_admin_mode(self):
        flows = Path(tempfile.mkdtemp())
        (flows / ".github" / "workflows").mkdir(parents=True)
        (flows / ".github" / "workflows" / "ci.yml").write_text("on: push")
        bare = Path(tempfile.mkdtemp())
        check = lambda path=flows, merge="": red_blocks("r", "o/r", path, "main", merge)  # noqa: E731
        none = done(out="[]")
        open_ = done(out=json.dumps({"protected": False}))
        found, calls = self.asked(check, none, open_)
        self.assertEqual((found.ok, calls[0].kwargs["env"]["GH_TOKEN"]), (True, "yours"))
        self.assertTrue(found.note.startswith("warning:"))
        found, _ = self.asked(lambda: check(merge="admin"), none, open_)
        self.assertFalse(found.ok)
        self.assertIn('drop merge = "admin"', found.detail)
        ruleset = done(out=json.dumps([{"type": "required_status_checks"}]))
        found, calls = self.asked(lambda: check(merge="admin"), ruleset)
        self.assertEqual((found.ok, found.note, len(calls)), (True, "", 1))
        found, _ = self.asked(check, done(out=json.dumps([{"type": "workflows"}])))
        self.assertEqual(found.note, "")
        classic = done(out=json.dumps({"protected": True, "protection": {"required_status_checks": {"contexts": ["ci"]}}}))
        found, _ = self.asked(lambda: check(merge="admin"), none, classic)
        self.assertEqual((found.ok, found.note), (True, ""))
        found, _ = self.asked(lambda: check(bare, "admin"), none, open_)
        self.assertTrue(found.ok)
        self.assertIn("no workflow files", found.note)
        refused = done(1, err="gh: Forbidden (HTTP 403)")
        for answers in ((refused, refused), (none, refused), (done(out="not json"), open_), (none, done(out="{}")), (done(out="{}"), open_)):
            found, _ = self.asked(lambda: check(merge="admin"), *answers)
            self.assertTrue(found.ok, answers)
            self.assertIn("warning: can't tell", found.note)

    def test_every_repo_on_github_is_asked_whether_a_red_check_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            passed = Result("p", True)
            for slug, missing, times in (("o/r", (), 1), ("o/r", ("api.github.com",), 0), ("", (), 0)):
                with mock.patch("workshop.doctor.pipelines", return_value=(passed, [])), mock.patch("workshop.doctor.source_check", return_value=passed), mock.patch("workshop.doctor.github_repo", return_value=slug), mock.patch("workshop.doctor.subprocess.run", return_value=done()), mock.patch("workshop.doctor.Tools.file_at", return_value=None), mock.patch("workshop.doctor.red_blocks", return_value=passed) as asked:
                    found = {r.name: r for r in _repo("r", {"path": tmp, "merge": "admin"}, {}, [], missing=missing)}
                self.assertEqual(asked.call_count, times)
                if missing:
                    self.assertTrue(found["r required checks"].skipped)
                if times:
                    self.assertEqual(asked.call_args.args[4], "admin")

    def test_a_wrong_auto_approve_fails(self):
        for value, ok in ((["ticket", "docs"], True), ("ticket", False), (["made-up"], False)):
            with mock.patch("workshop.doctor._repo", return_value=[]), mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._try", return_value=Result("x", True)), mock.patch("workshop.doctor.models", return_value=[]):
                found = {r.name: r.ok for r in doctor({"repos": {"r": {"auto_approve": value}}}, False)}
            self.assertEqual(found["r auto_approve"], ok, value)

    def test_the_token_file_warns_where_others_can_read_it(self):
        path = Path(tempfile.mkdtemp()) / "token"
        path.write_text(TOKEN)
        for bits, warns in ((0o600, False), (0o640, True), (0o604, True)):
            path.chmod(bits)
            self.assertEqual(token_file(path).note.startswith("warning:"), warns)

    def repo_names(self, token):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".git").mkdir()
            passed = Result("p", True)
            with mock.patch("workshop.doctor.pipelines", return_value=(passed, [])), mock.patch("workshop.doctor.source_check", return_value=passed), mock.patch("workshop.doctor.github_repo", return_value="o/r"), mock.patch("workshop.doctor.subprocess.run", return_value=done()), mock.patch("workshop.doctor.Tools.file_at", return_value=None):
                return [r.name for r in _repo("r", {"path": tmp}, {}, [], token)]

    def test_a_repo_is_checked_only_with_a_token(self):
        wanted = {f"r {what}" for what in ("token reads", "token pushes", "git uses the token", "token writes", "base protection")}
        self.assertLessEqual(wanted, set(self.repo_names(TOKEN)))
        self.assertFalse(wanted & set(self.repo_names("")))

    def test_no_result_holds_the_token(self):
        path = Path(tempfile.mkdtemp()) / "token"
        path.write_text(TOKEN)
        shown = [Result("r launch", False, f"agent is blocked: {TOKEN}", f"saw {TOKEN}")]
        with mock.patch("workshop.doctor._repo", side_effect=lambda *args: [args[9](r) for r in shown]), mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._try", return_value=Result("x", True)), mock.patch("workshop.doctor.models", return_value=[]):
            found = doctor({"github": {"agent_token_file": str(path)}, "repos": {"r": {}}}, token=TOKEN)
        self.assertIn("agent token file", [r.name for r in found])
        self.assertNotIn(TOKEN, repr(found))
        self.assertIn("<agent token>", repr(found))


class BackToBoard(unittest.TestCase):
    def leave(self, focused):
        tools = Tools()
        spaces = {"result": {"workspaces": [{"workspace_id": "w1", "focused": focused}]}}
        with mock.patch("workshop.tools.run_json", return_value=spaces), mock.patch.object(Tools, "open_board") as board:
            tools.back_to_board("w1:p1")
        return board.called

    def test_only_if_you_are_in_the_workspace_that_is_going(self):
        self.assertTrue(self.leave(True))
        self.assertFalse(self.leave(False))


class PendingWrites(unittest.TestCase):
    def test_retrying_writes_are_noted_and_given_up_ones_fail(self):
        entry = {"repo": "r", "key": "1", "kind": "move", "move": "review", "tries": 2, "reason": "no answer", "gave_up": False}
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "runs"
            self.assertEqual(pending_writes(runs), Result("work item writes", True))
            path = Path(tmp) / "pending.json"
            path.write_text(json.dumps({"writes": [entry]}), encoding="utf-8")
            found = pending_writes(runs)
            self.assertTrue(found.ok)
            self.assertIn("r/1 the move to review, 2 tries: no answer", found.note)
            path.write_text(json.dumps({"writes": [entry | {"gave_up": True, "tries": 10}]}), encoding="utf-8")
            found = pending_writes(runs)
            self.assertFalse(found.ok)
            self.assertIn("10 tries", found.detail)


class Quarantined(unittest.TestCase):
    CFG = {"repos": {"r": {"path": "/r", "source": "github"}}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runs = Path(tmp.name) / "runs"

    def found(self, labels):
        source = mock.Mock(label="ai", **{"labels.side_effect": labels})
        with mock.patch("workshop.doctor.make_source", return_value=source):
            return quarantined(self.CFG, self.runs)

    def test_a_work_item_is_listed_while_it_has_the_label(self):
        self.assertEqual(self.found([]), Result("quarantined work items", True))
        self.assertFalse(self.runs.exists())
        Store(self.runs.parent).note("r", "7", "quarantined", runs=3, reasons=["a", "b\nmore", "c"])
        self.assertEqual(self.found([["ai-quarantined"]]), Result("quarantined work items", True, note="r/7 after 3 failed runs: a; b; c"))
        self.assertEqual(self.found([["ai-claimed"]]).note, "")
        self.assertIn("r/7 after 3 failed runs (label not checked: no answer)", self.found(ToolError("no answer")).note)

    def test_an_intent_file_has_no_label_so_its_quarantine_is_listed_as_logged(self):
        cfg = {"repos": {"md": {"path": "/r", "source": "markdown", "intents": "/r/intents"}}}
        Store(self.runs.parent).note("md", "idea", "quarantined", runs=3, reasons=["a"])
        self.assertEqual(quarantined(cfg, self.runs).note, "md/idea after 3 failed runs: a")


class HerdrSession(unittest.TestCase):
    def test_a_shell_in_another_herdr_server_is_warned_and_one_in_ours_is_not(self):
        ours = str(Path.home() / ".config/herdr/herdr.sock")
        for here, warned in ((ours, False), ("", False), ("/run/named.sock", True)):
            with self.subTest(here=here), mock.patch.dict(os.environ, {"HERDR_SOCKET_PATH": here}):
                found = other_server()
                self.assertTrue(found.ok)
                self.assertEqual(found.note.startswith("warning:") and "herdr_socket" in found.note and here in found.note, warned)

    def test_a_session_record_without_a_field_cleanup_reads_is_a_gap(self):
        config = Path(tempfile.mkdtemp())
        work = Path(tempfile.mkdtemp())
        (config / "sessions").mkdir()
        record = {"pid": os.getpid(), "procStart": transcripts.started(os.getpid()), "sessionId": "s", "cwd": str(work)}
        for left_out in (None, "procStart", "sessionId", "pid"):
            with self.subTest(left_out=left_out), mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(config)}):
                (config / "sessions" / "1.json").write_text(json.dumps({k: v for k, v in record.items() if k != left_out}), encoding="utf-8")
                self.assertEqual(transcripts.unread_sessions(work, 0), [f"sessions/<pid>.json {left_out}"] if left_out else [])


class TempSpace(unittest.TestCase):
    def test_a_transcript_without_the_scratchpad_field_is_a_gap(self):
        folder = Path(tempfile.mkdtemp())
        reply = {"type": "assistant", "message": {"id": "m", "model": "x", "usage": {}}}
        (folder / "s.jsonl").write_text(json.dumps(reply) + "\n", encoding="utf-8")
        missing, _ = transcripts.unread(folder, 0)
        self.assertIn("attachment.snapshot.scratchpadDirectory", missing)
        note = {"type": "attachment", "attachment": {"type": "environment", "snapshot": {"scratchpadDirectory": "/t/claude-1/s/a/scratchpad"}}}
        (folder / "s.jsonl").write_text("\n".join(json.dumps(e) for e in (reply, note)) + "\n", encoding="utf-8")
        self.assertNotIn("attachment.snapshot.scratchpadDirectory", transcripts.unread(folder, 0)[0])

    def space(self, files, ffree, blocks=1000, bfree=900):
        return temp_space(Path("/tmp"), lambda folder: mock.Mock(f_files=files, f_ffree=ffree, f_blocks=blocks, f_bfree=bfree))

    def test_over_on_inodes_warns_with_both_figures(self):
        found = self.space(1_000_000, 50_000)
        self.assertEqual(found.ok, True)
        self.assertTrue(found.note.startswith("warning:"))
        self.assertIn("inodes 95% used and space 10% used", found.note)

    def test_over_on_space_warns(self):
        found = self.space(1_000_000, 900_000, bfree=100)
        self.assertTrue(found.note.startswith("warning:"))
        self.assertIn("inodes 10% used and space 90% used", found.note)

    def test_under_both_says_nothing(self):
        self.assertEqual(self.space(1_000_000, 900_000).note, "")

    def test_a_filesystem_with_no_inode_count_gives_no_warning_and_no_error(self):
        found = self.space(0, 0)
        self.assertEqual((found.ok, found.note), (True, ""))
        self.assertIn("space 90% used", self.space(0, 0, bfree=100).note)

    def test_a_folder_that_cannot_be_read_is_skipped(self):
        def refuse(folder):
            raise OSError("no such folder")
        self.assertTrue(temp_space(Path("/nope"), refuse).skipped)

    def test_a_filesystem_held_in_memory_adds_the_hint_and_one_on_disk_does_not(self):
        for held, hint in ((True, True), (False, False)):
            with mock.patch("workshop.doctor._tmpfs", return_value=held):
                note = self.space(1_000_000, 50_000).note
            self.assertEqual("CLAUDE_CODE_TMPDIR" in note, hint)

    def test_tmpfs_is_read_from_the_mount_table_by_the_longest_mount_holding_the_folder(self):
        table = "/dev/sda1 / ext4 rw 0 0\ntmpfs /tmp tmpfs rw 0 0\n/dev/sdb1 /tmp/disk ext4 rw 0 0\n"
        with mock.patch.object(Path, "read_text", return_value=table):
            self.assertTrue(_tmpfs(Path("/tmp")))
            self.assertTrue(_tmpfs(Path("/tmp/x")))
            self.assertFalse(_tmpfs(Path("/tmp/disk/x")))
            self.assertFalse(_tmpfs(Path("/home")))
        with mock.patch.object(Path, "read_text", side_effect=OSError("none")):
            self.assertFalse(_tmpfs(Path("/tmp")))

    def test_doctor_checks_the_temp_folders_and_shows_the_warning(self):
        warned = Result("/tmp space", True, note="warning: /tmp is over 80% full")
        with mock.patch("workshop.doctor.temp_space", return_value=warned) as checked, mock.patch("workshop.doctor.temp_folder", return_value="/claude-temp"), mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor.settings_check", return_value=Result("s", True)), mock.patch("workshop.doctor._try", side_effect=lambda name, *a: Result(name, True)), mock.patch("workshop.doctor._repo", return_value=[]), mock.patch("workshop.doctor.models", return_value=[]):
            found = doctor({"repos": {"a": {"path": "/a"}}}, launch=False)
        self.assertIn(warned, found)
        self.assertIn(Path("/tmp"), [call.args[0] for call in checked.call_args_list])
        self.assertIn(Path("/claude-temp"), [call.args[0] for call in checked.call_args_list])


if __name__ == "__main__":
    unittest.main()


class Source(unittest.TestCase):
    JIRA = {"base_url": "https://x.test", "email": "a@b", "token": ""}

    def test_a_jira_repo_without_a_token_fails_before_searching(self):
        # Jira answers a search without a login, with nothing found, so "0 ready" proved nothing.
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch("workshop.sources.JiraSource.ready") as ready:
            found = source_check("etl", {"path": "/r", "source": "jira"}, self.JIRA)
        self.assertFalse(found.ok)
        self.assertIn("no Jira token", found.detail)
        ready.assert_not_called()

    def test_a_jira_repo_says_who_it_signs_in_as(self):
        with mock.patch("workshop.sources.JiraSource.login", return_value="Sam"), mock.patch("workshop.sources.JiraSource.ready", return_value=["AB-1"]):
            found = source_check("etl", {"path": "/r", "source": "jira"}, {**self.JIRA, "token": "t"})
        self.assertTrue(found.ok)
        self.assertEqual(found.note, "1 ready, as Sam")

    def test_a_resolution_jira_doesnt_have_fails(self):
        moves = {"merged": {"status": "Done", "resolution": "Done"}, "dropped": {"status": "Done", "resolution": "Won't do"}}
        with mock.patch("workshop.sources.JiraSource.login", return_value="Sam"), mock.patch("workshop.sources.JiraSource._call", return_value=[{"name": "Done"}, {"name": "Won't Do"}]):
            found = source_check("etl", {"path": "/r", "source": "jira"}, {**self.JIRA, "token": "t", "moves": moves})
        self.assertFalse(found.ok)
        self.assertIn("Won't do", found.detail)


class ClaudeSettings(unittest.TestCase):
    def test_opusplan_and_plan_mode_warn(self):
        for found, said in (({"model": "opusplan"}, "model is opusplan"), ({"model": "opusplan[1m]"}, "model is opusplan"), ({"permissions": {"defaultMode": "plan"}}, "defaultMode is plan")):
            result = settings_check("yours", found)
            self.assertTrue(result.ok)
            self.assertIn(f"warning: {'permissions.' if 'permissions' in found else ''}{said}", result.note)

    def test_other_settings_and_nonsense_say_nothing(self):
        for found in ({"model": "opus", "permissions": {"defaultMode": "auto"}}, {"permissions": []}, [], None):
            self.assertEqual(settings_check("yours", found).note, "")

    def test_a_repos_own_are_checked_and_a_bad_file_says_nothing(self):
        repo = Path(tempfile.mkdtemp())
        self.assertEqual(repo_settings("r", repo).note, "")
        (repo / ".claude").mkdir()
        for text, warns in (('{"model": "opusplan"}', True), ("{", False), ("[1]", False)):
            (repo / ".claude" / "settings.json").write_text(text)
            self.assertEqual(repo_settings("r", repo).note.startswith("warning:"), warns)

    def test_a_repos_commands_that_run_its_own_files_warn(self):
        repo = Path(tempfile.mkdtemp())
        (repo / ".claude").mkdir()
        (repo / "scripts").mkdir()
        (repo / "scripts" / "check.sh").write_text("")

        def hook(**command):
            return {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", **command}]}]}}

        for found, key in (
            (hook(command="bash scripts/check.sh"), "hooks"),
            (hook(command='"$CLAUDE_PROJECT_DIR"/.claude/hooks/x.sh'), "hooks"),
            (hook(command="bash", args=["./scripts/check.sh"]), "hooks"),
            ({"statusLine": {"type": "command", "command": "sh scripts/check.sh"}}, "statusLine"),
            ({"fileSuggestion": {"type": "command", "command": "scripts/check.sh"}}, "fileSuggestion"),
            ({"apiKeyHelper": "./scripts/check.sh"}, "apiKeyHelper"),
            ({"awsAuthRefresh": "scripts/check.sh --quiet"}, "awsAuthRefresh"),
            (hook(command="jq . /dev/null; echo " + "x" * 300), None),
            ({"hooks": [1], "statusLine": 3, "apiKeyHelper": None}, None),
            ({"permissions": {"allow": ["Edit(~/.config/workshop/**)"], "additionalDirectories": ["~/.config/workshop"]}}, None),
        ):
            (repo / ".claude" / "settings.json").write_text(json.dumps(found))
            note = repo_settings("r", repo).note
            self.assertEqual(note.startswith(f"warning: {key} runs a file in the checkout") if key else note == "", True, (found, note))

    def test_doctor_checks_yours(self):
        config = Path(tempfile.mkdtemp())
        (config / "settings.json").write_text('{"model": "opusplan"}')
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(config)}), mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._try", return_value=Result("x", True)):
            found = {r.name: r for r in doctor({"repos": {}}, launch=False)}
        self.assertIn("opusplan", found["your Claude settings"].note)

    def test_doctor_warns_of_your_advisor_model(self):
        config = Path(tempfile.mkdtemp())
        (config / "settings.json").write_text('{"advisorModel": "fable"}')
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(config)}), mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._try", return_value=Result("x", True)):
            found = {r.name: r for r in doctor({"repos": {}}, launch=False)}
        self.assertTrue(found["your Claude settings"].ok)
        self.assertEqual(found["your Claude settings"].note, "warning: advisorModel is fable, which agents inherit")


def steps(*agents):
    return {"name": "mine", "steps": [{"id": id, "kind": "agent", **keys} for id, keys in agents]}


class Models(unittest.TestCase):
    def check(self, *loaded, answers=None, launch=True):
        def claude(prompt, model, tools, **how):
            found = (answers or {}).get(model, [f"claude-{model}-9"])
            if isinstance(found, Exception):
                raise found
            return {"models": found}

        with mock.patch("workshop.doctor.Tools") as tools:
            tools.return_value.claude.side_effect = claude
            results = {r.name: r for r in list(models(list(loaded), launch))}
        return results, [c.args[1] for c in tools.return_value.claude.call_args_list]

    def test_each_name_is_probed_once_including_the_steps_workshop_slots_in(self):
        found, probed = self.check(steps(("a", {"model": "opus"}), ("b", {"model": "sonnet", "advisor": "opus"})), steps(("a", {"model": "opus"})))
        self.assertEqual(sorted(probed), ["opus", "sonnet"])
        self.assertTrue(all(r.ok for r in found.values()))
        self.assertIn("workshop.restack", found["model sonnet"].note)

    def test_a_failed_probe_names_its_steps(self):
        found, _ = self.check(steps(("a", {"model": "made-up"}), ("b", {"model": "made-up"})), answers={"made-up": ToolError("claude failed: no such model")})
        self.assertFalse(found["model made-up"].ok)
        self.assertIn("mine.a, mine.b: claude failed: no such model", found["model made-up"].detail)

    def test_another_model_answering_instead_fails(self):
        loaded = steps(("a", {"model": "fable"}), ("b", {"model": "claude-opus-9"}))
        found, _ = self.check(loaded, answers={"fable": ["claude-opus-9"], "claude-opus-9": ["claude-opus-9-5"]})
        self.assertIn("claude-opus-9 answered instead", found["model fable"].detail)
        self.assertFalse(found["model claude-opus-9"].ok)

    def test_long_context_full_ids_and_names_claude_chooses_pass(self):
        loaded = steps(("a", {"model": "opus[1m]"}), ("b", {"model": "claude-haiku-9"}), ("c", {"model": "opusplan"}))
        found, _ = self.check(loaded, answers={"opus[1m]": ["claude-opus-9[1m]"], "claude-haiku-9": ["claude-haiku-9-20260101"], "opusplan": ["claude-sonnet-9"]})
        self.assertTrue(all(r.ok for r in found.values()), found)

    def test_nothing_is_probed_without_a_launch(self):
        found, probed = self.check(steps(("a", {"model": "opus"})), launch=False)
        self.assertEqual((probed, found["models"].note), ([], "not probed under --no-launch"))

    def test_a_step_in_a_file_that_names_an_advisor_warns(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "mine.toml").write_text('steps = ["pr-text"]\n\n[step.pr-text]\nadvisor = "opus"\n')
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(folder)}):
            found, _ = self.check(load("mine"), launch=False)
        warned = found["advisor mine.pr-text"]
        self.assertTrue(warned.ok)
        self.assertEqual(warned.note, "warning: advisor is opus. Claude Code turns the advisor off on 5 January 2027, so take the setting out")

    def test_a_replaced_cell_that_names_an_advisor_warns_with_its_cell(self):
        repo = {"profiles": {"S-low": {"step": {"build": {"advisor": "fable"}}}}}
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(Path(tempfile.mkdtemp()))}):
            _, cells = profiles("r", repo, Path(tempfile.mkdtemp()))
        found, _ = self.check(*cells, launch=False)
        self.assertEqual([name for name in found if name.startswith("advisor")], ["advisor ticket.build in cell S-low"])
        self.assertIn("advisor is fable", found["advisor ticket.build in cell S-low"].note)

    def test_the_shipped_config_and_an_empty_advisor_say_nothing(self):
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(Path(tempfile.mkdtemp()))}):
            _, cells = profiles("r", {}, Path(tempfile.mkdtemp()))
            shipped = [load(path.stem) for path in SHIPPED.glob("*.toml")]
        found, _ = self.check(*shipped, *cells, steps(("a", {"model": "opus", "advisor": ""})), launch=False)
        self.assertEqual([name for name in found if name.startswith("advisor")], [])

    def test_an_advisor_model_you_dont_have_is_not_probed(self):
        found, probed = self.check(steps(("a", {"model": "opus", "advisor": "made-up"})), answers={"made-up": ToolError("claude failed: no such model")})
        self.assertNotIn("made-up", probed)
        self.assertTrue(all(r.ok for r in found.values()), found)

    def test_one_line_names_every_repo_that_has_the_advisor(self):
        mine = steps(("a", {"model": "opus", "advisor": "fable"}))
        found, _ = self.check(mine | {"repo": "r"}, mine | {"repo": "s"}, launch=False)
        self.assertIn("advisor is fable in r, s.", found["advisor mine.a"].note)

    def test_the_pipelines_a_run_loads_without_being_named_are_checked(self):
        folder, checkout = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        (checkout / ".git").mkdir()
        for name in ("mine", "fix-conflict", "other"):
            (folder / f"{name}.toml").write_text('steps = ["pr-text"]\n\n[step.pr-text]\nadvisor = "opus"\n')
        repo = {"path": str(checkout), "conflict_pipeline": "other", "profiles": {"S-low": {"prepare": "mine"}}}
        with mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(folder), "WORKSHOP_REPOS": str(Path(tempfile.mkdtemp()))}), mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._try", return_value=Result("x", True)):
            found = {r.name: r for r in doctor({"repos": {"r": repo}}, launch=False)}
        for name in ("mine", "fix-conflict", "other"):
            self.assertIn("in r.", found[f"advisor {name}.pr-text"].note)


class Preflight(unittest.TestCase):
    def check(self, command, **options):
        return preflight("r", Path(tempfile.mkdtemp()), command, **options)

    def test_a_passing_login_check(self):
        found = self.check(["true", "echo signed in"])
        self.assertEqual((found.name, found.ok, found.detail), ("r preflight", True, ""))

    def test_a_failing_one_shows_its_last_line(self):
        found = self.check("echo checking; echo 'run: aws sso login' >&2; exit 2")
        self.assertEqual((found.ok, found.detail), (False, "exit 2: run: aws sso login"))

    def test_a_hanging_one_is_stopped_with_everything_it_started(self):
        started = time.monotonic()
        found = self.check("echo $$; sleep 30 & wait", limit=0.5)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(found.ok, False)
        self.assertTrue(found.detail.startswith("didn't finish in 0.5 seconds: "), found.detail)
        group = found.detail.rsplit(" ", 1)[1]
        for _ in range(500):
            left = [line.split() for line in subprocess.run(["ps", "-eo", "pgid=,stat="], capture_output=True, text=True).stdout.split("\n")]
            if not [line for line in left if line[:1] == [group] and not line[1].startswith("Z")]:
                break
            time.sleep(0.01)
        else:
            self.fail("the sleep it started is still running")

    def test_doctor_runs_it_even_without_a_launch(self):
        repo = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        with mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._try", return_value=Result("x", True)), mock.patch("workshop.doctor.source_check", return_value=Result("s", True)):
            found = doctor({"repos": {"r": {"path": str(repo), "commands": {"preflight": "exit 1"}}}}, launch=False)
        self.assertEqual([r.ok for r in found if r.name == "r preflight"], [False])


class Order(unittest.TestCase):
    def test_the_results_keep_their_names_and_order(self):
        def result(name):
            return lambda *_, **__: Result(name, True)

        with tempfile.TemporaryDirectory() as tmp:
            stubs = {"unresolved": mock.Mock(return_value=[]), "_tools": result_list("tools"), "_scanners": result_list("scanners"), "settings_check": result("claude settings"), "temp_space": result("temp"), "temp_folder": mock.Mock(return_value=""),
                     "_try": lambda name, *_: Result(name, True), "other_server": result("other server"), "up_to_date": result("workshop version"), "pending_writes": result("work item writes"), "quarantined": result("quarantined"), "run_folder": result("run folder"),
                     "prose_skill_check": result("prose skill"), "_repo": lambda name, *_, **__: [Result(f"{name} repo", True)], "models": result_list("models"), "probe_run": result("probe")}
            with mock.patch.multiple("workshop.doctor", **stubs):
                found = doctor({"repos": {"a": {"path": "/a", "auto_approve": []}, "b": {"path": "/b"}}}, launch=False, runs=Path(tmp), probe=True)
        self.assertEqual([r.name for r in found if "without you" not in r.name], ["tools", "scanners", "claude settings", "temp", "run folder", "name resolution", "gh login", "herdr server", "other server", "workshop version", "work item writes", "quarantined", "prose skill", "a auto_approve", "a repo", "b repo", "models", "probe"])


def result_list(name):
    return lambda *_, **__: [Result(name, True)]


class NameResolution(unittest.TestCase):
    CFG = {"jira": {"base_url": "https://x.test"}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name) / "repo"
        self.resolv = Path(tmp.name) / "resolv.conf"
        self.resolv.write_text("# from tailscale\nnameserver 100.100.100.100\nnameserver 10.0.0.1\nsearch x.test\n")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "one"], cwd=repo, check=True)
        subprocess.run(["git", "update-ref", "refs/remotes/origin/main", "HEAD"], cwd=repo, check=True)
        self.cfg = self.CFG | {"repos": {name: {"path": str(repo), "source": name} for name in ("github", "jira")}}

    def found(self, *down):
        def lookup(host, *args):
            if host in down:
                raise socket.gaierror("Temporary failure in name resolution")
            return []

        source = mock.Mock(**{"ready.return_value": []})
        with mock.patch("socket.getaddrinfo", side_effect=lookup), mock.patch("workshop.shell.RESOLV", self.resolv, create=True), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor.settings_check", return_value=Result("s", True)), mock.patch("workshop.doctor._try", side_effect=lambda name, *a: Result(name, True)), mock.patch("workshop.doctor.make_source", return_value=source):
            return {r.name: r for r in doctor(self.cfg, launch=False)}

    def assert_skipped(self, result, host):
        self.assertEqual((result.ok, result.skipped, result.note), (True, True, f"skipped: DNS can't resolve {host}"))

    def test_everything_resolving_runs_every_source_check(self):
        found = self.found()
        self.assertIn("name resolution", found)
        self.assertTrue(found["name resolution"].ok)
        for name in ("github source", "jira source"):
            self.assertEqual((found[name].skipped, found[name].note.startswith("0 ready")), (False, True))

    def test_a_malformed_host_counts_as_unresolved(self):
        from workshop.shell import unresolved

        self.assertEqual(unresolved(["x..test"]), ["x..test"])  # the real getaddrinfo, which raises before any lookup

    def test_a_url_with_no_readable_host_leaves_nothing_to_check(self):
        from workshop.shell import hosts

        self.assertEqual(hosts({"jira": {"base_url": "https://[acme"}}), ["api.github.com"])

    def test_only_github_failing_fails_once_and_skips_its_sources(self):
        found = self.found("api.github.com")
        self.assertIn("name resolution", found)
        self.assertFalse(found["name resolution"].ok)
        self.assertEqual(found["name resolution"].detail, f"DNS can't resolve api.github.com (nameservers in {self.resolv}: 100.100.100.100, 10.0.0.1)")
        self.assert_skipped(found["github source"], "api.github.com")
        self.assert_skipped(found["gh login"], "api.github.com")
        self.assertFalse(found["jira source"].skipped)
        self.assertFalse(found["herdr server"].skipped)

    def test_both_failing_is_one_line_naming_both(self):
        found = self.found("api.github.com", "x.test")
        self.assertIn("api.github.com, x.test", found["name resolution"].detail)
        self.assertEqual([name for name, r in found.items() if not r.ok and "DNS" in r.detail], ["name resolution"])
        self.assert_skipped(found["github source"], "api.github.com")
        self.assert_skipped(found["jira source"], "x.test")

    def test_the_agent_token_checks_are_skipped_without_github(self):
        with mock.patch("workshop.doctor.token_checks") as checked:
            results = _repo("r", self.cfg["repos"]["github"], {}, [], "agent-token-for-tests", ["api.github.com"])
        checked.assert_not_called()
        self.assert_skipped(next(r for r in results if r.name == "r token checks"), "api.github.com")

    def test_the_lead_token_checks_are_skipped_without_github(self):
        with mock.patch("workshop.doctor.lead_token_checks") as checked:
            results = _repo("r", self.cfg["repos"]["github"], {}, [], missing=["api.github.com"], lead="lead-token-for-tests")
        checked.assert_not_called()
        self.assert_skipped(next(r for r in results if r.name == "r Principal token checks"), "api.github.com")

    def test_the_marking_ready_check_is_skipped_without_github(self):
        repo = self.cfg["repos"]["github"] | {"auto_approve": ["ticket"]}
        with mock.patch("workshop.doctor.ready_merges") as checked, mock.patch("workshop.doctor.github_repo", return_value="o/r"):
            results = _repo("r", repo, {}, [], missing=["api.github.com"])
        checked.assert_not_called()
        self.assert_skipped(next(r for r in results if r.name == "r marking ready"), "api.github.com")

    def test_no_resolv_conf_says_none_are_listed(self):
        from workshop.shell import dns_failure

        missing = self.resolv.with_name("none")
        self.assertEqual(dns_failure(["api.github.com"], missing), f"DNS can't resolve api.github.com (nameservers: none listed in {missing})")


class KeptOnResume(unittest.TestCase):
    def test_the_checkout_keeps_the_steps_model_and_never_commits_it(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q", str(work)], check=True)
        (work / ".claude").mkdir()
        (work / ".claude" / "settings.local.json").write_text(json.dumps({"model": "opusplan", "env": {"A": "1"}}))
        with mock.patch("workshop.tools.permission_mode", return_value="auto"):
            keep_on_resume(work, "opus", "fable", (work / ".claude" / "settings.local.json").read_text())
        kept = json.loads((work / ".claude" / "settings.local.json").read_text())
        self.assertEqual(kept | {"permissions": kept["permissions"]["defaultMode"]}, {"model": "opus", "env": {"A": "1"}, "advisorModel": "fable", "permissions": "auto", "allowedMcpServers": []})
        status = subprocess.run(["git", "status", "--porcelain"], cwd=work, capture_output=True, text=True).stdout
        self.assertEqual(status, "")


class AgentAllow(unittest.TestCase):
    def test_a_phrase_lifts_every_deny_rule_that_holds_it_and_nothing_else(self):
        from workshop import tools
        before = agent_settings(Path("/w"), base="main")["permissions"]["deny"]
        with mock.patch.object(tools, "AGENT_ALLOW", ["gh api"]):
            after = agent_settings(Path("/w"), base="main")["permissions"]["deny"]
        self.assertEqual(after, [rule for rule in before if "gh api" not in rule])
        self.assertIn("Bash(gh api graphql *)", before)
        self.assertIn("Bash(gh pr merge *)", after)


class OldSteps(unittest.TestCase):
    NAMES = {"requirements": "interview-work-item-requirements", "design": "interview-work-item-design", "grill-plan": "interview-work-item", "draft-plan": "write-work-item"}

    def setUp(self):
        self.own, self.path = own_folder(self), Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.path)
        (self.path / ".git").mkdir()
        self.prompts = self.own.parent / "prompts"
        self.prompts.mkdir()

    def found(self):
        with mock.patch("workshop.doctor.source_check", return_value=Result("s", True)):
            return {result.name: result for result in _repo("r", {"path": str(self.path)}, {}, [])}

    def test_it_warns_of_each_old_step_with_its_file_and_new_name_and_passes(self):
        file = self.own / "mine.toml"
        file.write_text(f"steps = {json.dumps(list(self.NAMES))}\n")
        result = self.found()["r old step names"]
        self.assertTrue(result.ok)
        self.assertTrue(result.note.startswith("warning: "), result.note)
        for old, new in self.NAMES.items():
            self.assertIn(f"`{old}` to `{new}` in `{file}`", result.note)

    def test_it_says_nothing_of_a_pipeline_with_no_old_step(self):
        (self.own / "mine.toml").write_text('steps = ["build", "design"]\n\n[step.design]\nkind = "gate"\nreport = "build"\n')
        (self.own / "broken.toml").write_text("steps = [[")
        (self.own / "odd.toml").write_text('steps = "design"\nstep = 1\n')
        found = self.found()
        self.assertNotIn("r old step names", found)
        self.assertNotIn("r old prompt names", found)

    def test_it_warns_of_your_prompt_under_an_old_name_with_the_new_file_name(self):
        for old, new in (("grill-requirements", "interview-work-item"), ("grill-design", "interview-work-item"), ("grill-plan", "interview-work-item"), ("draft-plan", "write-work-item")):
            with self.subTest(old):
                file = self.prompts / f"{old}.md"
                file.write_text("Ask.\n")
                result = self.found()["r old prompt names"]
                self.assertTrue(result.ok)
                self.assertIn(f"`{file}` to `{new}.md`", result.note)
                file.unlink()


class ProfileTable(unittest.TestCase):
    def test_it_lists_the_nine_cells_and_marks_the_ones_the_repo_replaced(self):
        found, cells = profiles("r", {"profiles": {"S-low": {"rounds": 2, "max_usd": 7}}}, None)
        self.assertTrue(found.ok)
        lines = found.note.splitlines()
        self.assertEqual([line.split(":")[0] for line in lines], ["S-low (replaced)", "S-medium", "S-high", "M-low", "M-medium", "M-high", "L-low", "L-medium", "L-high"])
        self.assertIn("rounds 2, $7", lines[0])
        self.assertIn("$10", lines[3])
        self.assertEqual(len(cells), 9)

    def test_it_says_when_the_repos_own_pipeline_leaves_the_table_unused(self):
        self.assertTrue(profiles("r", {"pipeline": "gated"}, None)[0].note.startswith("unused"))

    def test_a_bad_override_fails_the_check_and_says_which_cell(self):
        for repo, text in (({"profiles": {"S-low": {"max_usd": -1}}}, "profiles.S-low: max_usd"), ({"profiles": {"M-low": {"steps": ["nope"]}}}, "no step called nope"), ({"profiles": {"XL-low": {}}}, "XL-low")):
            with self.subTest(repo):
                found, cells = profiles("r", repo, None)
                self.assertFalse(found.ok)
                self.assertIn(text, found.detail)
                self.assertEqual(cells, [])
