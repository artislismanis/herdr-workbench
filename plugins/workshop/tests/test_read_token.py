import isolation  # noqa: F401
import dataclasses
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case, to_draft  # noqa: E402
from test_doctor import answer, done, flag_file  # noqa: E402
from workshop import launch  # noqa: E402
from workshop.doctor import Result, doctor, push_refused, read_token_checks, token_file, token_gap  # noqa: E402
from workshop.shell import Unanswered  # noqa: E402
from workshop.tools import KIND_VAR, Tools, token_env, token_vars  # noqa: E402

BUILD, READ = "build-token-for-tests", "read-token-for-tests"
BUILDS, READS = token_env(BUILD), token_env(READ)


def repo():
    work = Path(tempfile.mkdtemp())
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    return work


def started(tools, work, read_only, before=None):
    flag = flag_file()
    real = subprocess.run

    def run(*args, **options):
        return "" if args[0] == "herdr" else real(args, capture_output=True, text=True, check=True, **options).stdout

    with mock.patch("workshop.tools.run", side_effect=run), mock.patch("workshop.tools.permission_mode", return_value="auto"):
        tools.start_agent("a", "p1", Path("/runs/x"), work=work, flag=flag, read_only=read_only, before=before)
    return flag, {k: v for k, v in json.loads(flag.read_text()).get("env", {}).items() if k not in ("WORKSHOP_AGENT_ROLE", "WORKSHOP_AGENT_GRANT")} or None, json.loads((work / ".claude" / "settings.local.json").read_text()).get("env")


class Config(unittest.TestCase):
    def test_the_read_only_file_gives_one_token_and_is_checked_like_the_builders(self):
        folder = Path(tempfile.mkdtemp())
        found = folder / "read"
        found.write_text(f"{READ}\n")
        self.assertEqual(launch.read_only_token({"github": {"read_only_token_file": str(found)}}), READ)
        self.assertEqual((launch.read_only_token({"github": {}}), launch.read_only_token({})), ("", ""))
        for text, why in ((None, "can't read"), ("", "must hold one token"), (f"{READ} more", "must hold one token")):
            if text is None:
                found.unlink()
            else:
                found.write_text(text)
            with self.assertRaisesRegex(ValueError, f"github.read_only_token_file: .*{why}") as bad:
                launch.read_only_token({"github": {"read_only_token_file": str(found)}})
            self.assertIn(str(found), str(bad.exception))
            self.assertNotIn(READ, str(bad.exception))
        for value in ("read", "", 3):
            with self.assertRaisesRegex(ValueError, "github.read_only_token_file must be a full path"):
                launch.read_only_token({"github": {"read_only_token_file": value}})


class Who(unittest.TestCase):
    def test_who_gets_which_token(self):
        for agent, read, read_only, wanted in ((BUILD, READ, True, READS), (BUILD, READ, False, BUILDS), ("", READ, True, READS), ("", READ, False, {}), (BUILD, "", True, BUILDS), (BUILD, "", False, BUILDS), ("", "", True, {})):
            self.assertEqual(token_vars(agent, read, read_only), wanted, (agent, read, read_only))
            self.assertEqual(Tools(agent, read).env_for(read_only), wanted)

    def test_each_kind_of_start_holds_its_own_token_in_both_files(self):
        for read_only, wanted, kind in ((True, READS, "read"), (False, BUILDS, "build")):
            _, flag, local = started(Tools(BUILD, READ), repo(), read_only)
            self.assertEqual((flag, local), (wanted | {KIND_VAR: kind}, READS))  # a resume has no flag, so the hook gives the builder its own

    def test_with_only_the_read_key_a_builder_never_holds_it_even_where_an_earlier_run_left_it(self):
        _, flag, local = started(Tools("", READ), repo(), True)
        self.assertEqual((flag, local), (READS | {KIND_VAR: "read"}, READS))
        left = json.dumps({"env": {**READS, "MINE": "1"}})
        _, flag, local = started(Tools("", READ), repo(), False, before=left)
        self.assertEqual((flag, local), ({KIND_VAR: "build"}, {"MINE": "1"}))

    def test_a_token_you_put_in_the_settings_survives_for_an_agent_that_gets_none(self):
        _, flag, local = started(Tools("", READ), repo(), False, before=json.dumps({"env": {"GH_TOKEN": "yours"}}))
        self.assertEqual((flag, local), ({KIND_VAR: "build"}, {"GH_TOKEN": "yours"}))

    def test_the_guards_hold_with_only_the_read_key(self):
        work = repo()
        (work / ".gitignore").write_text("!.claude/settings.local.json\n")
        (work / ".claude").mkdir()
        for read_only in (True, False):
            with self.assertRaisesRegex(Exception, "doesn't ignore") as refused:
                started(Tools("", READ), work, read_only)
            self.assertNotIn(READ, str(refused.exception))
        self.assertTrue(Tools("", READ)._secret(".claude/settings.local.json"))

    def test_a_talk_is_read_only_and_a_single_call_too_but_a_publisher_keeps_the_builders(self):
        with tempfile.TemporaryDirectory() as files, mock.patch("workshop.tools.run") as called:
            Tools(BUILD, READ).talk("p1", Path(files), "hello")
            typed = called.call_args.args[-1]
            self.assertEqual(json.loads((Path(files) / "talk-settings.json").read_text())["env"], READS | {"WORKSHOP_AGENT_ROLE": "talk"})  # a talk records its role, and the guard passes it
        self.assertNotIn(READ, typed)
        reply = subprocess.CompletedProcess([], 0, json.dumps({"result": "ok", "usage": {}}), "")
        for tools, writes, wanted in ((Tools(BUILD, READ), False, READS), (Tools(BUILD, READ), True, BUILDS), (Tools("", READ), True, None), (Tools(BUILD), False, BUILDS)):
            with mock.patch("workshop.tools.subprocess.run", return_value=reply) as called, mock.patch.dict(os.environ, {"GH_TOKEN": "yours"}, clear=True):
                tools.claude("hi", "haiku", ["Read"], writes=writes)
            env = called.call_args.kwargs["env"]
            self.assertEqual({k: env[k] for k in BUILDS} if wanted else env, wanted or None)
            self.assertNotIn(READ, " ".join(called.call_args.args[0]))

    def test_a_one_shot_call_carries_its_tags_in_its_settings_after_yours_and_none_without(self):
        reply = subprocess.CompletedProcess([], 0, json.dumps({"result": "ok", "usage": {}}), "")
        tags = {"repo": "r", "ticket": "T-1", "step": "pr text"}
        for yours, given, wanted in (({}, tags, "repo=r,ticket=T-1,step=pr%20text"), ({"env": {"OTEL_RESOURCE_ATTRIBUTES": "host=dev"}}, tags, "host=dev,repo=r,ticket=T-1,step=pr%20text"), ({}, None, None)):
            with mock.patch("workshop.tools.subprocess.run", return_value=reply) as called, mock.patch("workshop.tools.claude_settings", return_value=yours), mock.patch.dict(os.environ, {}, clear=True):
                Tools("", "").claude("hi", "haiku", [], tags=given)
            args = called.call_args.args[0]
            self.assertEqual(json.loads(args[args.index("--settings") + 1]).get("env", {}).get("OTEL_RESOURCE_ATTRIBUTES"), wanted)
            self.assertNotIn("OTEL_RESOURCE_ATTRIBUTES", called.call_args.kwargs["env"] or {})
        with mock.patch("workshop.tools.subprocess.run", return_value=reply) as called, mock.patch("workshop.tools.claude_settings", return_value={}), mock.patch.dict(os.environ, {"OTEL_RESOURCE_ATTRIBUTES": "mine=1"}, clear=True):
            Tools(BUILD, READ).claude("hi", "haiku", [], writes=True, tags=tags)
        args = called.call_args.args[0]
        self.assertEqual(json.loads(args[args.index("--settings") + 1])["env"]["OTEL_RESOURCE_ATTRIBUTES"], "mine=1,repo=r,ticket=T-1,step=pr%20text")
        self.assertEqual(called.call_args.kwargs["env"]["GH_TOKEN"], BUILD)

    def test_the_copy_of_changed_settings_holds_no_token(self):
        self.assertEqual(Tools(BUILD, READ).redacted(f"a {BUILD} b {READ}"), "a <token> b <token>")


class InTheEngine(Case):
    def setUp(self):
        super().setUp()
        self.tools.read_token = READ

    def test_a_read_only_step_and_a_builder_each_start_with_their_own_kind(self):
        run = self.start()
        self.assertEqual(self.tools.kinds, [("start", True)])
        self.assertEqual(json.loads(self.tools.local)["env"], {"GH_TOKEN": "read"})
        self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(self.tools.kinds[-1], ("start", False))
        self.assertEqual(json.loads(self.tools.local)["env"], {"GH_TOKEN": "build"})

    def test_with_the_key_unset_no_token_is_written(self):
        self.tools.read_token = ""
        run = self.start()
        self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertNotIn("env", json.loads(self.tools.local))

    def test_an_agent_left_with_the_other_kind_starts_again_at_handover_and_one_of_its_kind_stays(self):
        run = self.start()
        self.tools.statuses[run.agent] = "idle"
        self.engine._brief_lead(run)
        self.assertEqual((self.tools.started, run.agent_kind), ([run.agent], "read"))
        run = self.finish_agent(run, run.agent, "tasks", "VERDICT: READY\n")
        self.assertEqual(run.agent_kind, "stale")  # a builder started in the shared settings
        self.tools.statuses[run.agent] = "idle"
        self.engine._brief_lead(run)
        self.assertEqual((self.tools.started.count(run.agent), self.tools.kinds[-1], run.agent_kind), (2, ("start", True), "read"))
        self.assertEqual(json.loads(self.tools.local)["env"], {"GH_TOKEN": "read"})

    def test_a_talk_gets_the_read_only_token_before_any_resume_and_is_closed_when_a_builder_starts(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual(json.loads(self.tools.local)["env"], {"GH_TOKEN": "build"})
        self.engine._park(run, "Stopped for something else")
        self.engine.talk(run)
        self.assertEqual((json.loads(self.tools.local)["env"], run.talk_pane, run.agent_kind), ({"GH_TOKEN": "read"}, "p2", "stale"))
        run = self.engine.retry(run)
        self.assertEqual((json.loads(self.tools.local)["env"], run.talk_pane, "p2" in self.tools.closed), ({"GH_TOKEN": "build"}, "", True))

    def test_a_talk_beside_a_read_only_agent_leaves_the_settings_and_the_agent_alone(self):
        run = self.start()
        self.engine._park(run, "Stopped for something else")
        self.tools.kinds.clear()
        self.engine.talk(run)
        self.assertEqual((self.tools.kinds, run.talk_pane, run.agent_kind), ([], "p2", "read"))

    def builder_stopped_with_a_talk(self):
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.engine._park(run, "A question")
        self.engine.talk(run)
        return run

    def test_a_talk_keeps_the_model_and_launch_profile_of_the_builder_beside_it(self):
        run = self.builder_stopped_with_a_talk()
        self.assertEqual((json.loads(self.tools.local)["env"], self.tools.kept_launches[-1]), ({"GH_TOKEN": "read"}, self.tools.launches[run.step_agent or run.agent]))
        self.assertEqual(self.tools.kept[-1][1:], (run.current.get("model", ""), run.current.get("advisor", ""), *self.tools.kept[-1][3:]))

    def test_answering_a_live_builder_closes_the_talk_and_puts_its_settings_back(self):
        run = self.builder_stopped_with_a_talk()
        agent = run.step_agent or run.agent
        self.tools.statuses[agent], run.phase = "idle", "prompted"
        run = self.engine.answer(run, "Go on")
        self.assertEqual((json.loads(self.tools.local)["env"], run.talk_pane, "p2" in self.tools.closed), ({"GH_TOKEN": "build"}, "", True))
        self.assertEqual((self.tools.kept_launches[-1], "Go on" in self.tools.prompts[-1][1]), (self.tools.launches[agent], True))

    def test_a_fix_run_in_the_worktree_closes_the_talk_of_the_delivery(self):
        run = self.builder_stopped_with_a_talk()
        fix = dataclasses.replace(run, key="DE-2", talk_pane="")
        self.engine._wrote_kind(fix, "build")
        self.assertEqual((self.engine.store.load(run.repo, run.key).talk_pane, "p2" in self.tools.closed), ("", True))

    def test_a_restart_keeps_the_talk_so_the_next_builder_can_close_it(self):
        self.builder_stopped_with_a_talk()
        again = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, restart=True)
        self.assertEqual((again.talk_pane, "p2" in self.tools.closed), ("p2", False))
        self.engine._wrote_kind(again, "build")
        self.assertEqual((again.talk_pane, "p2" in self.tools.closed), ("", True))

    def test_an_agent_still_at_work_is_never_replaced(self):
        run = self.start()
        run.agent_kind = "stale"  # holds the other kind, so the next step replaces it
        self.tools.at_work.add(run.pane)
        self.tools.closed.clear()
        with self.assertRaises(Unanswered):
            self.engine._prompt_agent(run, run.current)
        self.assertEqual(self.tools.closed, [])

    def test_with_the_key_unset_a_talk_and_the_agents_stay_as_they_were(self):
        self.tools.read_token = ""
        run = self.start()
        self.engine._park(run, "Stopped for something else")
        self.engine.talk(run)
        run = self.engine.retry(run)
        self.assertEqual((self.tools.kinds, run.talk_pane, run.agent_kind, self.tools.closed), ([("start", True)], "", "", []))

    def test_at_handover_the_local_settings_hold_the_lead_steps_token_and_in_a_step_that_steps_own(self):
        run = self.start()
        self.engine._keep_lead(run)
        self.assertEqual((self.tools.kinds[-1], run.agent_kind), (("keep", True), "read"))
        run.step = 1  # the builder's step, where the file is put back for a resume
        self.engine._keep_lead(run, handover=False)
        self.assertEqual((self.tools.kinds[-1], run.agent_kind), (("keep", False), "stale"))
        self.assertEqual(json.loads(self.tools.local)["env"], {"GH_TOKEN": "build"})

    def test_a_gone_agent_starts_again_with_its_steps_own_kind_and_puts_the_file_back(self):
        run = self.start()
        self.tools.statuses[run.agent] = "gone"
        run = self.engine.advance(run)
        self.assertEqual(self.tools.kinds, [("start", True), ("start", True)])
        self.tools.local = json.dumps({"hooks": {}})
        self.engine._restore_settings(run)
        self.assertEqual(self.tools.local, self.engine.store.read("local-settings.json")[run.worktree]["wrote"])
        self.assertEqual(json.loads(self.tools.local)["env"], {"GH_TOKEN": "read"})

    def test_a_copy_of_settings_an_agent_changed_has_no_token(self):
        run = self.start()
        self.tools.local = json.dumps({"hooks": {}, "env": {"GH_TOKEN": "read"}})
        self.engine._restore_settings(run)
        self.assertNotIn("read", (self.engine.store.files(run) / "settings.local.changed.json").read_text())


class Doctor(unittest.TestCase):
    def asked(self, check, *answers):
        with mock.patch("workshop.doctor.subprocess.run", side_effect=list(answers)) as called, mock.patch.dict(os.environ, {"GH_TOKEN": "yours"}, clear=True):
            return check(), called.call_args_list

    https = done(out="https://github.com/o/r.git\n")
    filled = done(out=f"password={READ}\n")

    def test_the_read_only_token_is_checked_for_reading_and_refused_a_push_a_label_and_a_pull_request(self):
        refused = done(128, err="remote: Permission to o/r.git denied to x.\nfatal: unable to access: The requested URL returned error: 403")
        with mock.patch("workshop.doctor.github_repo", return_value="o/r"):
            found, calls = self.asked(lambda: read_token_checks("r", Path("/r"), READ), self.https, self.filled, answer(200), refused, answer(403), answer(403), answer(403))
        self.assertEqual([(r.name, r.ok) for r in found], [("r read-only token reads", True), ("r git uses the read-only token", True), ("r read-only token push refused", True), ("r read-only token writes", True)])
        self.assertEqual({c.kwargs["env"]["GH_TOKEN"] for c in calls if "env" in c.kwargs and c.kwargs["env"].get("GH_TOKEN") != "yours"}, {READ})

    def test_each_thing_github_allows_fails_by_name(self):
        ok = Result("u", True)
        found, _ = self.asked(lambda: push_refused("r", Path("/r"), "o/r", READ, ok), done())
        self.assertEqual((found.ok, "can push to o/r" in found.detail), (False, True))
        with mock.patch("workshop.doctor.github_repo", return_value="o/r"):
            found, _ = self.asked(lambda: read_token_checks("r", Path("/r"), READ), self.https, self.filled, answer(200), done(), answer(422), answer(201), answer(403))
        self.assertEqual([r.ok for r in found], [True, True, False, False])
        self.assertIn("can write issues, pulls", found[3].detail)

    def test_only_a_refusal_from_github_proves_it(self):
        ok = Result("u", True)
        for err in ("fatal: unable to access: Could not resolve host", "fatal: Authentication failed", "exit 1"):
            found, _ = self.asked(lambda: push_refused("r", Path("/r"), "o/r", READ, ok), done(128, err=err))
            self.assertFalse(found.ok, err)
            self.assertIn("can't tell", found.detail)
        found, calls = self.asked(lambda: push_refused("r", Path("/r"), "o/r", READ, Result("u", False, "another login")), done())
        self.assertEqual((found.ok, calls), (False, []))
        for answers in ((answer(500), answer(500), answer(500)), (answer(404), answer(0, code=1), answer(403))):
            with mock.patch("workshop.doctor.github_repo", return_value="o/r"):
                found, _ = self.asked(lambda: read_token_checks("r", Path("/r"), READ), self.https, self.filled, answer(200), done(128, err="fatal: 500"), *answers)
            self.assertTrue(found[3].ok)
            self.assertIn("warning: can't tell", found[3].note)
            self.assertFalse(found[2].ok)

    def test_an_ssh_origin_proves_nothing_and_warns_the_agent_uses_your_key(self):
        with mock.patch("workshop.doctor.github_repo", return_value="o/r"):
            found, calls = self.asked(lambda: read_token_checks("r", Path("/r"), READ), done(out="git@github.com:o/r.git"), answer(200), answer(403), answer(403), answer(403))
        self.assertIn("read-only agent's push uses your key", found[1].note)
        self.assertEqual((found[2].ok, "proved nothing" in found[2].note), (True, True))
        self.assertFalse(any(c.args[0][:2] == ["git", "push"] for c in calls))

    def test_the_token_expiry_and_file_mode_warn_for_the_read_only_file_too(self):
        path = Path(tempfile.mkdtemp()) / "read"
        path.write_text(READ)
        path.chmod(0o644)
        found = token_file(path, "read-only token file")
        self.assertEqual((found.name, found.note.startswith("warning:")), ("read-only token file", True))
        with mock.patch("workshop.doctor.github_repo", return_value="o/r"):
            reads, _ = self.asked(lambda: read_token_checks("r", Path("/r"), READ), self.https, self.filled, answer(200, "Github-Authentication-Token-Expiration: 2999-01-01 00:00:00 UTC\n"), done(128, err="403"), answer(403), answer(403), answer(403))
        self.assertIn("the token expires 2999-01-01", reads[0].note)

    def run_doctor(self, agent, read):
        files = Path(tempfile.mkdtemp())
        github = {}
        for key, token in (("agent_token_file", agent), ("read_only_token_file", read)):
            if token:
                (files / key).write_text(token)
                github[key] = str(files / key)
        shown = [Result("r launch", False, f"saw {agent} and {read}", f"saw {read}")]
        with mock.patch("workshop.doctor._repo", return_value=shown), mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._try", return_value=Result("x", True)), mock.patch("workshop.doctor.models", return_value=[]):
            return doctor({"github": github, "repos": {"r": {}}}, token=agent, read=read)

    def test_builders_using_your_login_is_warned_of_only_with_just_the_read_key(self):
        for agent, read, warns in (("", READ, True), (BUILD, READ, False), (BUILD, "", False), ("", "", False)):
            found = self.run_doctor(agent, read)
            self.assertEqual(any(r.name == "builder token" and "full gh login" in r.note for r in found), warns, (agent, read))

    def test_no_result_holds_either_token(self):
        found = self.run_doctor(BUILD, READ)
        self.assertIn("read-only token file", [r.name for r in found])
        self.assertNotIn(READ, repr(found))
        self.assertNotIn(BUILD, repr(found))

    def test_a_launched_agent_that_holds_the_other_kinds_token_fails(self):
        for settings in (READS, BUILDS):
            with mock.patch("workshop.doctor.Tools") as tools:
                tools.return_value.launched_settings.return_value = {"env": settings}
                tools.return_value.local_settings.return_value = json.dumps({"env": settings})
                held = token_gap(Path("/w"), "p", {}, READ) if settings is READS else token_gap(Path("/w"), "p", {}, BUILD)
                self.assertIn("other kind", held)
                self.assertEqual(token_gap(Path("/w"), "p", settings), "")
