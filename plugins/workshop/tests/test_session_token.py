import isolation  # noqa: F401
import io
import os
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_read_token import BUILD, BUILDS, READ, READS, repo, started  # noqa: E402
from workshop import livecheck, session_token  # noqa: E402
from workshop.doctor import token_gap  # noqa: E402
from workshop.tools import GUARD_HOOK, SESSION_HOOK, Launch, Tools, with_session_hook  # noqa: E402


def hook(root, build, read, session, environ):
    """The hook as Claude Code runs it, and what it left for the agent's shell."""
    target = Path(tempfile.mkdtemp()) / "env"
    session_token.session_token(root, build, read, json.dumps({"session_id": session}), {**environ, "CLAUDE_ENV_FILE": str(target)})
    return target.read_text() if target.exists() else ""


class Resume(unittest.TestCase):
    """A herdr restart brings an agent back with its folder and session id and nothing else, so the hook gets no flags."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def start(self, build, read, session, kind, role="run", grant=()):
        """What workshop does at a start: it writes the record, before the agent exists."""
        record = self.root / "agent-settings" / "sessions" / session
        record.parent.mkdir(parents=True, exist_ok=True)
        if kind:
            record.write_text(kind)
        if role:
            record.with_name(f"{session}.guard").write_text(json.dumps({"role": role, "grant": list(grant)}))

    def resume(self, build, read, session):
        return hook(self.root, build, read, session, {})

    def test_each_agent_in_one_worktree_gets_the_token_of_its_own_kind(self):
        work = repo()
        tools = Tools(BUILD, READ)
        for read_only in (True, False):
            started(tools, work, read_only)
        local = json.loads((work / ".claude" / "settings.local.json").read_text())
        self.assertEqual(local["env"], READS)  # the builder started last, and the file still holds the one that can't write
        self.assertEqual(local["hooks"]["SessionStart"][0]["hooks"][0]["command"], SESSION_HOOK)
        self.start(BUILD, READ, "lead-1", "read")
        self.start(BUILD, READ, "builder-1", "build")
        self.assertIn(f"GH_TOKEN={READ}", self.resume(BUILD, READ, "lead-1"))
        self.assertIn(f"GITHUB_TOKEN={BUILD}", self.resume(BUILD, READ, "builder-1"))
        self.assertNotIn(BUILD, self.resume(BUILD, READ, "lead-1"))

    def guard(self, session, command, environ=None, tool="Bash"):
        event = json.dumps({"session_id": session, "tool_name": tool, "tool_input": {"command": command}})
        return session_token.acting_guard(self.root, event, environ or {})

    def test_a_resumed_run_agent_is_refused_the_acting_commands(self):
        self.start(BUILD, READ, "builder-1", "build")
        for command in ("workshop approve r/5", "uv run workshop merge https://x", "cd /w && workshop retry r/5", "herdr pane run 1-2 x"):
            self.assertTrue(self.guard("builder-1", command), command)
        for command in ("workshop status --json", "workshop follow-up 5 f.md", "git status"):
            self.assertEqual(self.guard("builder-1", command), "", command)
        self.assertEqual(self.guard("builder-1", "workshop approve r/5", tool="Read"), "")

    def test_a_resumed_run_agent_is_refused_them_over_a_joined_line(self):
        self.start(BUILD, READ, "builder-1", "build")
        for command in ("workshop \\\napprove r/5", "herdr pane \\\nrun 1-2 x", "uv run \\\n  workshop \\\n  merge https://x"):
            self.assertTrue(self.guard("builder-1", command), command)
        self.assertEqual(self.guard("builder-1", "workshop \\\nstatus --json"), "")

    def test_a_comment_that_ends_in_a_backslash_hides_no_command_after_it(self):
        self.start(BUILD, READ, "builder-1", "build")
        for command in ("herdr  pane run 1-2 x", "herdr\tpane run 1-2 x", "herdr pane \\\nrun 1-2 x", "workshop  approve r/5"):
            for comment in ("# note \\\n", "true # note \\\n"):
                self.assertTrue(self.guard("builder-1", comment + command), comment + command)
        self.assertEqual(self.guard("builder-1", "# note \\\nworkshop  status --json"), "")

    def test_a_resumed_run_agent_with_no_read_only_key_is_refused_too(self):
        self.start(BUILD, READ, "builder-1", "")
        self.assertTrue(self.guard("builder-1", "workshop approve r/5"))

    def test_a_resumed_run_agent_can_run_what_its_step_grants_and_no_more(self):
        self.start(BUILD, READ, "check-1", "build", grant=("start",))
        self.assertEqual(self.guard("check-1", "workshop start r 5"), "")
        self.assertTrue(self.guard("check-1", "workshop approve r/5"))

    def test_the_live_check_step_grants_start_by_flag_and_in_the_record(self):
        from workshop.engine_base import LIVE_CHECK_STEP
        from workshop.tools import launch_profile
        launch = launch_profile(LIVE_CHECK_STEP, Path("/w"), skills=False)
        self.assertEqual(launch.grant, ("start",))
        self.assertEqual(self.recorded(Tools(BUILD), "run", launch), {"role": "run", "grant": ["start"]})
        self.start(BUILD, READ, "check-1", "build", grant=launch.grant)
        self.assertEqual(self.guard("check-1", "workshop start r 5"), "")

    def recorded(self, tools, role, launch=None, read_only=False):
        """What a start writes under the session id it gives the agent."""
        with mock.patch("workshop.tools.state_root", return_value=self.root):
            args = tools.record_session(read_only, launch, role=role)
        return json.loads((self.root / "agent-settings" / "sessions" / f"{args[1]}.guard").read_text())

    def test_a_start_records_its_role_and_grant_with_no_read_only_key_too(self):
        self.assertEqual(self.recorded(Tools(BUILD), "run"), {"role": "run", "grant": []})
        self.assertEqual(self.recorded(Tools(BUILD, READ), "talk", read_only=True), {"role": "talk", "grant": []})

    def test_a_recorded_talk_passes(self):
        self.start(BUILD, READ, "talk-1", "", role="talk")
        self.assertEqual(self.guard("talk-1", "workshop retry r/5"), "")

    def test_a_talk_or_your_own_session_has_no_record_and_passes(self):
        self.assertEqual(self.guard("yours", "workshop approve r/5"), "")
        self.assertEqual(self.guard("../escape", "workshop approve r/5"), "")

    def test_the_guard_exits_2_on_a_refusal_and_on_a_broken_event(self):
        self.start(BUILD, READ, "builder-1", "build")
        event = json.dumps({"session_id": "builder-1", "tool_name": "Bash", "tool_input": {"command": "workshop approve r/5"}})
        with mock.patch("sys.stdin", io.StringIO(event)), mock.patch("sys.stderr", io.StringIO()), mock.patch.dict("os.environ", clear=True):
            self.assertEqual(session_token.guard_main(self.root), 2)
        with mock.patch("sys.stdin", io.StringIO("not json")), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(session_token.guard_main(self.root), 2)

    def test_the_local_settings_carry_the_guard_beside_the_session_hook(self):
        work = repo()
        started(Tools(BUILD, READ), work, False)
        hooks = json.loads((work / ".claude" / "settings.local.json").read_text())["hooks"]
        self.assertEqual((hooks["PreToolUse"][0]["matcher"], hooks["PreToolUse"][0]["hooks"][0]["command"]), ("Bash", GUARD_HOOK))

    def test_a_session_with_no_record_is_left_as_it_is(self):
        self.assertEqual(self.resume(BUILD, READ, "yours"), "")
        self.assertEqual(self.resume(BUILD, READ, "../escape"), "")

    def test_a_resumed_live_check_agent_gets_its_own_config_and_state_back(self):
        own = {"WORKSHOP_CONFIG": "/s/c/config.toml", "XDG_STATE_HOME": "/s/c/state", "WORKSHOP_OUTER_CONFIG": "/real/config.toml"}
        with mock.patch("workshop.tools.state_root", return_value=self.root), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.permission_mode", return_value="auto"):
            Tools(BUILD).start_agent("a", "p1", Path("/runs/x"), flag=Path(tempfile.mkdtemp()) / "f.json", launch=Launch([], {"env": own}))
        args = called.call_args.args
        resumed = self.resume("", "", args[args.index("--session-id") + 1])
        self.assertEqual(resumed, "export WORKSHOP_CONFIG=/s/c/config.toml XDG_STATE_HOME=/s/c/state WORKSHOP_OUTER_CONFIG=/real/config.toml\n")
        self.assertEqual(self.resume("", "", "builder-1"), "")

    def test_a_check_with_a_read_token_gets_both_back(self):
        own = {"WORKSHOP_CONFIG": "/s/c/config.toml", "XDG_STATE_HOME": "/s/c/state", "WORKSHOP_OUTER_CONFIG": "/real/config.toml"}
        with mock.patch("workshop.tools.state_root", return_value=self.root), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.permission_mode", return_value="auto"):
            Tools(BUILD, READ).start_agent("a", "p1", Path("/runs/x"), flag=Path(tempfile.mkdtemp()) / "f.json", launch=Launch([], {"env": own}))
        args = called.call_args.args
        resumed = self.resume(BUILD, READ, args[args.index("--session-id") + 1])
        self.assertIn(f"GH_TOKEN={BUILD}", resumed)
        self.assertIn("WORKSHOP_CONFIG=/s/c/config.toml", resumed)

    def test_a_builder_with_no_token_of_its_own_gets_nothing_added(self):
        self.start("", READ, "builder-1", "build")
        self.start("", READ, "lead-1", "read")
        self.assertEqual(self.resume("", READ, "builder-1"), "")
        self.assertIn(READ, self.resume("", READ, "lead-1"))

    def test_the_environment_never_makes_a_record_or_picks_a_kind(self):
        self.assertEqual(hook(self.root, BUILD, READ, "x-1", {"WORKSHOP_AGENT_KIND": "build"}), "")
        self.assertFalse((self.root / "agent-settings").exists())
        self.assertEqual(self.resume(BUILD, READ, "x-1"), "")
        self.start(BUILD, READ, "lead-1", "read")
        got = hook(self.root, BUILD, READ, "lead-1", {"WORKSHOP_AGENT_KIND": "build"})
        self.assertIn(READ, got)
        self.assertNotIn(BUILD, got)

    def test_the_file_the_token_goes_into_is_private_whether_it_was_there_or_not(self):
        self.start(BUILD, READ, "builder-1", "build")
        old = os.umask(0o022)
        self.addCleanup(os.umask, old)
        for existed in (True, False):
            target = Path(tempfile.mkdtemp()) / "env"
            if existed:
                target.write_text("export A=1\n")
                target.chmod(0o644)
            session_token.session_token(self.root, BUILD, READ, json.dumps({"session_id": "builder-1"}), {"CLAUDE_ENV_FILE": str(target)})
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertIn(BUILD, target.read_text())

    def test_a_start_writes_the_record_of_its_kind_under_the_id_it_gives_the_agent(self):
        state = Path(tempfile.mkdtemp())
        for read_only, kind in ((True, "read"), (False, "build")):
            with mock.patch("workshop.tools.state_root", return_value=state), mock.patch("workshop.tools.run") as called, mock.patch("workshop.tools.permission_mode", return_value="auto"):
                Tools(BUILD, READ).start_agent("a", "p1", Path("/runs/x"), flag=Path(tempfile.mkdtemp()) / "f.json", read_only=read_only)
            args = called.call_args.args
            record = state / "agent-settings" / "sessions" / args[args.index("--session-id") + 1]
            self.assertEqual((record.read_text(), record.stat().st_mode & 0o777), (kind, 0o600))
        with tempfile.TemporaryDirectory() as files, mock.patch("workshop.tools.state_root", return_value=state), mock.patch("workshop.tools.run") as called:
            Tools(BUILD, READ).talk("p1", Path(files), "hello")
        session = called.call_args.args[-1].split("--session-id ")[1]
        self.assertEqual((state / "agent-settings" / "sessions" / session).read_text(), "read")

    def test_with_no_read_only_key_a_start_records_nothing(self):
        self.assertEqual(Tools(BUILD).record_session(False), [])

    def test_a_record_of_any_other_text_gives_no_token(self):
        self.start(BUILD, READ, "odd-1", "admin")
        self.assertEqual(self.resume(BUILD, READ, "odd-1"), "")

    def test_a_broken_hook_exits_clean_so_the_agent_keeps_the_token_in_the_file(self):
        with mock.patch("sys.stdin", io.StringIO("not json")):
            self.assertEqual(session_token.main(self.root, BUILD, READ), 0)


class Settings(unittest.TestCase):
    def test_a_check_agent_gets_the_hook_even_with_no_read_only_key(self):
        launch = Launch([], {"env": livecheck.env_of(Path("/s/c"))})
        with mock.patch("workshop.tools.keep_on_resume", return_value="") as kept:
            Tools(BUILD).keep_settings(Path("/w"), launch=launch)
            Tools(BUILD).keep_settings(Path("/w"))
        self.assertEqual([c.args[-1] for c in kept.call_args_list], [True, True])

    def test_with_only_the_agent_key_nothing_changes(self):
        _, flag, local = started(Tools(BUILD), repo(), False)
        self.assertEqual((flag, local), (BUILDS, BUILDS))
        work = repo()
        started(Tools(BUILD), work, False)
        self.assertEqual(json.loads((work / ".claude" / "settings.local.json").read_text())["hooks"]["PreToolUse"][0]["hooks"][0]["command"], GUARD_HOOK)

    def test_with_only_the_read_key_the_file_keeps_what_it_held_and_the_hook_is_in(self):
        work = repo()
        _, _, local = started(Tools("", READ), work, False)
        self.assertEqual(local, None)
        self.assertEqual(json.loads((work / ".claude" / "settings.local.json").read_text())["hooks"]["SessionStart"][0]["hooks"][0]["command"], SESSION_HOOK)

    def test_the_hook_joins_yours_goes_once_and_leaves_with_the_key(self):
        yours = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "mine"}]}], "Stop": [{"hooks": []}]}}
        once = with_session_hook(with_session_hook(yours, True), True)
        self.assertEqual([h["hooks"][0]["command"] for h in once["hooks"]["SessionStart"]], ["mine", SESSION_HOOK])
        self.assertEqual(with_session_hook(once, False)["hooks"]["SessionStart"], yours["hooks"]["SessionStart"])
        self.assertEqual(with_session_hook({"hooks": {"SessionStart": [{"hooks": [{"command": SESSION_HOOK}]}]}}, False), {})

    def test_the_doctor_wants_a_builder_to_hold_its_token_by_flag_and_the_read_one_in_the_file(self):
        with mock.patch("workshop.doctor.Tools") as tools:
            tools.return_value.launched_settings.return_value = {"env": BUILDS}
            tools.return_value.local_settings.return_value = json.dumps({"env": READS})
            self.assertEqual(token_gap(Path("/w"), "p", BUILDS, READ, READS), "")
            self.assertIn("settings.local.json", token_gap(Path("/w"), "p", BUILDS, READ))
            tools.return_value.launched_settings.return_value = {"env": READS}
            self.assertIn("missing", token_gap(Path("/w"), "p", BUILDS, READ, READS))


if __name__ == "__main__":
    unittest.main()
