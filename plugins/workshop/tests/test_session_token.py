import isolation  # noqa: F401
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_read_token import BUILD, BUILDS, READ, READS, repo, started  # noqa: E402
from workshop import session_token  # noqa: E402
from workshop.doctor import token_gap  # noqa: E402
from workshop.tools import GUARD_HOOK, KIND_VAR, SESSION_HOOK, Tools, with_session_hook  # noqa: E402


def hook(root, build, read, session, environ):
    """The hook as Claude Code runs it, and what it left for the agent's shell."""
    target = Path(tempfile.mkdtemp()) / "env"
    session_token.session_token(root, build, read, json.dumps({"session_id": session}), {**environ, "CLAUDE_ENV_FILE": str(target)})
    return target.read_text() if target.exists() else ""


class Resume(unittest.TestCase):
    """A herdr restart brings an agent back with its folder and session id and nothing else, so the hook gets no flags."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def start(self, build, read, session, kind):
        hook(self.root, build, read, session, {KIND_VAR: kind})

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

    def test_a_talk_or_your_own_session_has_no_record_and_passes(self):
        self.assertEqual(self.guard("yours", "workshop approve r/5"), "")
        self.assertEqual(self.guard("../escape", "workshop approve r/5"), "")

    def test_an_agent_started_by_flag_is_left_to_its_flags(self):
        self.start(BUILD, READ, "builder-1", "build")
        self.assertEqual(self.guard("builder-1", "workshop approve r/5", {KIND_VAR: "build"}), "")

    def test_the_guard_exits_2_on_a_refusal_and_0_on_a_broken_event(self):
        self.start(BUILD, READ, "builder-1", "build")
        event = json.dumps({"session_id": "builder-1", "tool_name": "Bash", "tool_input": {"command": "workshop approve r/5"}})
        with mock.patch("sys.stdin", io.StringIO(event)), mock.patch("sys.stderr", io.StringIO()), mock.patch.dict("os.environ", clear=True):
            self.assertEqual(session_token.guard_main(self.root), 2)
        with mock.patch("sys.stdin", io.StringIO("not json")), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(session_token.guard_main(self.root), 0)

    def test_the_local_settings_carry_the_guard_beside_the_session_hook(self):
        work = repo()
        started(Tools(BUILD, READ), work, False)
        hooks = json.loads((work / ".claude" / "settings.local.json").read_text())["hooks"]
        self.assertEqual((hooks["PreToolUse"][0]["matcher"], hooks["PreToolUse"][0]["hooks"][0]["command"]), ("Bash", GUARD_HOOK))

    def test_a_session_with_no_record_is_left_as_it_is(self):
        self.assertEqual(self.resume(BUILD, READ, "yours"), "")
        self.assertEqual(self.resume(BUILD, READ, "../escape"), "")

    def test_a_builder_with_no_token_of_its_own_gets_nothing_added(self):
        self.start("", READ, "builder-1", "build")
        self.start("", READ, "lead-1", "read")
        self.assertEqual(self.resume("", READ, "builder-1"), "")
        self.assertIn(READ, self.resume("", READ, "lead-1"))

    def test_the_record_holds_the_kind_and_no_token(self):
        self.start(BUILD, READ, "builder-1", "build")
        found = list((self.root / "agent-settings" / "sessions").iterdir())
        self.assertEqual([p.read_text() for p in found], ["build"])
        self.assertEqual(found[0].stat().st_mode & 0o777, 0o600)

    def test_a_broken_hook_exits_clean_so_the_agent_keeps_the_token_in_the_file(self):
        with mock.patch("sys.stdin", io.StringIO("not json")):
            self.assertEqual(session_token.main(self.root, BUILD, READ), 0)


class Settings(unittest.TestCase):
    def test_with_only_the_agent_key_nothing_changes(self):
        _, flag, local = started(Tools(BUILD), repo(), False)
        self.assertEqual((flag, local), (BUILDS, BUILDS))
        work = repo()
        started(Tools(BUILD), work, False)
        self.assertNotIn("hooks", json.loads((work / ".claude" / "settings.local.json").read_text()))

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
