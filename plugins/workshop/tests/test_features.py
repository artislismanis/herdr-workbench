"""A feature is one file in workshop/features/, and workshop finds it there with no list to edit."""

import isolation  # noqa: F401
import contextlib
import importlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_acting_commands
import test_events
import test_share
import test_stop_kinds
import workshop.doctor
from cli_patch import cli_patch
from fakes import Case
from workshop import __main__ as cli, events, features, tick
from workshop.store import Store

def broken(hook, error="ValueError('boom')"):
    return f"def {hook}(*args):\n    raise {error}\n"


class Hooks(unittest.TestCase):
    """A fault in one feature file costs that feature alone."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.engine = SimpleNamespace(store=Store(Path(folder.name)))
        self.engine.store.root.mkdir(exist_ok=True)

    def logged(self):
        return [(line["key"], line["reason"]) for line in self.engine.store.history() if line["type"] == "check_failed"]

    def consult(self):
        with mock.patch.object(tick.lead, "consult_proposals", return_value=None), mock.patch("workshop.features.digest.consult", return_value=None), mock.patch.object(tick.reconcile, "consult", return_value=[]), mock.patch.object(tick.followups, "consult", return_value=[]), redirect_stdout(io.StringIO()) as out:
            found = tick.consult_lead(SimpleNamespace(store=self.engine.store), {})
        return found, out.getvalue()

    def test_a_consult_that_raises_leaves_the_others_and_is_logged_once(self):
        with added(abad=broken("consult"), good="def consult(engine, cfg):\n    return {'x': 1}\n"):
            found, out = self.consult()
            self.assertIn(("", "good", "feature", {"x": 1}), found)
            self.assertIn("features/abad.py consult failed: ValueError: boom", out)
            self.assertIn("ValueError: boom", self.consult()[1])
        self.assertEqual(self.logged(), [("abad", "features/abad.py consult failed: ValueError: boom")])

    def test_a_new_error_or_one_after_it_worked_is_logged_again(self):
        for error in ("ValueError('boom')", "ValueError('other')", "", "ValueError('other')"):
            with added(abad=broken("consult", error) if error else "def consult(engine, cfg):\n    pass\n"):
                self.consult()
        self.assertEqual([reason.rpartition(" ")[2] for _, reason in self.logged()], ["boom", "other", "other"])

    def test_ctrl_c_still_ends_it(self):
        with added(abad=broken("consult", "KeyboardInterrupt")), self.assertRaises(KeyboardInterrupt):
            self.consult()

    def test_a_settle_that_raises_leaves_the_other_findings(self):
        good = "def settle(engine, found):\n    found.append('settled')\n"
        settled = []
        with added(abad=broken("settle"), good=good), redirect_stdout(io.StringIO()):
            tick.ask_lead(self.engine, {}, [("", "abad", "feature", []), ("", "good", "feature", settled)])
        self.assertEqual(settled, ["settled"])
        self.assertEqual(self.logged(), [("abad", "features/abad.py settle failed: ValueError: boom")])

    def test_a_doctor_that_raises_is_a_failed_result_and_the_rest_print(self):
        good = "from ..doctor import Result\n\ndef doctor(cfg):\n    return [Result('zz fine', True)]\n"
        with added(abad=broken("doctor"), zgood=good):
            found = {result.name: result for result in features.doctor_results({})}
        self.assertEqual((found["feature abad"].ok, found["feature abad"].detail), (False, "features/abad.py doctor failed: ValueError: boom"))
        self.assertTrue(found["zz fine"].ok)

    def test_an_agent_token_in_the_error_of_a_doctor_stays_masked(self):
        with added(abad=broken("doctor", "ValueError('sekrit-token')")), mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor._try", return_value=workshop.doctor.Result("x", True)), mock.patch("workshop.doctor.settings_check", return_value=workshop.doctor.Result("s", True)), mock.patch("workshop.doctor.models", return_value=[]), mock.patch("workshop.doctor.token_file", return_value=workshop.doctor.Result("t", True)):
            found = workshop.doctor.doctor({"repos": {}, "github": {"agent_token_file": "/t"}}, launch=False, token="sekrit-token")
        said = next(result.detail for result in found if result.name == "feature abad")
        self.assertNotIn("sekrit-token", said)


class Checks(unittest.TestCase):
    """A settings check that raises stops every command but doctor, with the file named."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = Path(folder.name) / "config.toml"
        config.write_text("[repos]\n[abad]\n", encoding="utf-8")
        patch = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": folder.name})
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_check_that_raises_stops_a_command_with_one_line(self):
        for hook in ("check_settings", "check_config"):
            for command in ("list", "tick"):
                with self.subTest(hook=hook, command=command), added(abad=broken(hook)):
                    self.assertEqual(run(command), (1, "", f"workshop: features/abad.py {hook} failed: ValueError: boom"))

    def test_doctor_names_it_and_still_prints_the_rest(self):
        objects = "def check_config(cfg):\n    return 'zz objects'\n"
        fine = workshop.doctor.Result("s", True)
        with added(abad=broken("check_config"), zbad=objects), mock.patch("workshop.doctor.unresolved", return_value=[]), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor.settings_check", return_value=fine), mock.patch("workshop.doctor.models", return_value=[]):
            code, out, _ = run("doctor")
        self.assertEqual(code, 1)
        self.assertIn("FAIL feature abad: features/abad.py check_config failed: ValueError: boom", out)
        self.assertIn("FAIL feature zbad: zz objects", out)
        self.assertIn("ok   s", out)


class OnTheEngine(Case):
    def test_a_tick_ended_that_raises_leaves_the_others_and_the_tick_finishes(self):
        names = ("advance_all", "ask_lead", "check_tickets", "check_approvals", "finish_merges", "watch_prs", "check_outcomes", "start_reviews", "check_chat", "start_ready", "start_sweeps", "note_herdr")
        good = "def tick_ended(engine, cfg):\n    cfg['ran'] = True\n"
        cfg = {"repos": {}}
        with contextlib.ExitStack() as stack:
            for name in names:
                stack.enter_context(cli_patch(name))
            with added(abad=broken("tick_ended"), good=good), mock.patch.object(tick.lead, "resume"), redirect_stdout(io.StringIO()):
                tick.tick(self.engine, cfg)
        self.assertTrue(cfg["ran"])
        self.assertIn("features/abad.py tick_ended failed: ValueError: boom", [line.get("reason") for line in self.engine.store.history()])

    def test_a_pr_opened_that_raises_still_records_the_pr(self):
        with added(abad=broken("pr_opened")), redirect_stdout(io.StringIO()):
            run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertNotEqual(run.status, "parked")
        self.assertTrue(run.pr)
        self.assertEqual(run.counted_pr, run.pr)
        self.assertIn("features/abad.py pr_opened failed: ValueError: boom", [line.get("reason") for line in self.engine.store.history()])

    def test_a_run_hook_that_raises_leaves_the_others_and_the_run_goes_on(self):
        for hook in ("prompt_added", "turn_ended", "step_finished", "sent_back"):
            with self.subTest(hook):
                self.setUp()
                good = f"CALLS = []\n\ndef {hook}(*args):\n    CALLS.append(1)\n"
                with added(abad=broken(hook), zgood=good), redirect_stdout(io.StringIO()):
                    run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: CHANGES_NEEDED\n")
                    self.assertTrue(features.having(hook)["zgood"].CALLS)
                self.assertNotEqual(run.status, "parked")
                self.assertEqual(run.current["id"], "implement")
                self.assertIn(f"features/abad.py {hook} failed: ValueError: boom", [line.get("reason") for line in self.engine.store.history()])


def entries(text):
    """Each usage entry, as ` | ` also splits the flags inside square brackets."""
    found, word = [], ""
    for part in text.removeprefix("Usage: workshop ").split(" | "):
        word = f"{word} | {part}" if word else part
        if word.count("[") == word.count("]"):
            found.append(word)
            word = ""
    return found


PLUGIN = Path(__file__).resolve().parents[1]
ECHO = """from . import Command


def echo(engine, cfg, argv, locked):
    locked(lambda: print("echo", *argv[1:]))


COMMANDS = {"echo": Command("echo <word>", 1, echo)}
"""
NOTED = """from ..events import Event, Field

EVENTS = {"noted": Event("2026-12-22", "A test logged it.", {"word": Field("any text")})}
"""


@contextmanager
def added(**files):
    """Feature files from a temporary folder. Tests run side by side, so none writes to features/."""
    with tempfile.TemporaryDirectory() as folder:
        for name, text in files.items():
            Path(folder, f"{name}.py").write_text(text, encoding="utf-8")
        with mock.patch.object(features, "__path__", [*features.__path__, folder]):
            importlib.invalidate_caches()
            try:
                yield Path(folder)
            finally:
                for name in files:
                    sys.modules.pop(f"workshop.features.{name}", None)
                    vars(features).pop(name, None)


def run(*argv):
    with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
        code = cli.main(list(argv))
    return code, out.getvalue().strip(), err.getvalue().strip()


class Added(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = Path(folder.name) / "config.toml"
        config.write_text("[repos]\n", encoding="utf-8")
        patch = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": folder.name})
        patch.start()
        self.addCleanup(patch.stop)

    def test_its_command_runs_and_help_prints_its_usage(self):
        with added(echo=ECHO):
            self.assertEqual(run("echo", "hi"), (0, "echo hi", ""))
            self.assertIn("echo <word>", entries(run("help")[1]))
            code, out, err = run("echo")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("echo <word>", err)

    def test_help_and_events_need_no_config(self):
        with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": "/nowhere/config.toml"}):
            self.assertEqual(run("help")[0], 0)
            code, out, _ = run("events")
        self.assertEqual(code, 0)
        self.assertIn("## `landed`", out)

    def test_the_store_logs_its_event_and_events_prints_it(self):
        store = Store(Path(os.environ["XDG_STATE_HOME"]))
        with added(noted=NOTED):
            store.note("r", "1", "noted", word="x")
            with self.assertRaisesRegex(events.Refused, "a noted event needs word"):
                store.note("r", "1", "noted")
            self.assertIn("## `noted`", run("events")[1])
            self.assertIn("noted", [line["type"] for line in test_share.every_event()])
        self.assertEqual([line["type"] for line in store.history()], ["noted"])

    def test_a_name_used_twice_names_both_files(self):
        cases = (
            ({"one": ECHO, "two": ECHO}, "`echo` is in both features/one.py and features/two.py"),
            ({"one": NOTED, "two": NOTED}, "`noted` is in both features/one.py and features/two.py"),
            ({"echo": ECHO.replace('{"echo"', '{"tick"')}, "`tick` is in both __main__.py and features/echo.py"),
            ({"noted": NOTED.replace('{"noted"', '{"landed"')}, "`landed` is in both events.py and features/noted.py"),
        )
        for files, said in cases:
            with self.subTest(said), added(**files):
                self.assertEqual(run("help"), (1, "", f"workshop: {said}"))

    def test_a_file_that_wont_import_is_named_not_skipped(self):
        with added(bad="import no_such_module\n"):
            code, _, err = run("status")
        self.assertEqual(code, 1)
        self.assertIn("features/bad.py won't import: ModuleNotFoundError: No module named 'no_such_module'", err)

    def test_the_guard_holds_whatever_an_import_raises(self):
        for text in ("raise KeyboardInterrupt\n", "import asyncio\nraise asyncio.CancelledError\n"):
            with self.subTest(text), added(bad=text):
                for command, code in (("workshop approve r/5", 2), ("git status", 0)):
                    call = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "session_id": "s", "cwd": str(Path.home() / ".herdr" / "worktrees" / "r" / "b")})
                    with mock.patch("sys.stdin", io.StringIO(call)):
                        self.assertEqual(run("acting-guard")[0], code, command)
                self.assertIn("features/bad.py won't import", run("status")[2])

    def test_cli_patch_reaches_a_file_nothing_had_imported(self):
        with added(late="from ..launch import config\n"):
            self.assertNotIn("workshop.features.late", sys.modules)
            with cli_patch("config", return_value={}):
                self.assertEqual(sys.modules["workshop.features.late"].config(), {})
            self.assertIs(sys.modules["workshop.features.late"].config, cli.config)

    def test_the_scan_for_events_reads_feature_files(self):
        with added(odd='def log(store):\n    store.note("r", "1", "nowhere")\n'):
            self.assertIn("nowhere", [kind for _, kind, _, _ in test_events.calls()])
            result = unittest.TestResult()
            test_events.Events("test_every_event_the_code_logs_is_in_the_table_with_its_fields").run(result)
        self.assertFalse(result.wasSuccessful())

    def test_the_scan_for_stop_reasons_reads_feature_files(self):
        with added(odd='def stop(Park):\n    raise Park("Something no one wrote a kind for.")\n'):
            self.assertIn(("odd.py:2", "Something no one wrote a kind for."), test_stop_kinds.reasons())

    def test_a_command_must_not_both_read_and_act(self):
        reads = ECHO.replace("1, echo)", "1, echo, reads=True)")
        for name, text, rules, passes in (("unmarked", ECHO, {}, True), ("reads", reads, {}, True), ("reads and acts", reads, {"echo": ("*",)}, False)):
            with self.subTest(name), added(echo=text), mock.patch.dict(test_acting_commands.ACTING, rules):
                result = unittest.TestResult()
                test_acting_commands.Skill("test_each_command_is_acting_or_not_and_a_new_one_must_be_put_in_a_list").run(result)
                self.assertEqual(result.wasSuccessful(), passes)

    def test_it_is_asked_about_the_config_table_of_its_own_name_only(self):
        config = Path(os.environ["WORKSHOP_CONFIG"])
        with added(picky="def check_settings(table):\n    return f'picky got {table}'\n"):
            self.assertEqual(run("status"), (0, "", ""))
            config.write_text("[picky]\n", encoding="utf-8")
            self.assertEqual(run("status"), (1, "", f"workshop: {config}: picky got {{}}"))

    def test_its_doctor_results_come_last_with_tokens_masked(self):
        ill = "from ..doctor import Result\n\ndef doctor(cfg):\n    return [Result('ill', False, 'saw s3cret')]\n"
        with added(doctor=ill), mock.patch("workshop.doctor._tools", return_value=[]), mock.patch("workshop.doctor.unresolved", return_value=["github.com"]), mock.patch("workshop.doctor.models", return_value=[]):
            found = workshop.doctor.doctor({"github": {"agent_token_file": "/nowhere"}, "repos": {}}, launch=False, token="s3cret")
        self.assertEqual((found[-1].name, found[-1].detail), ("ill", "saw <agent token>"))

    def test_its_work_on_a_tick_is_settled_with_what_it_consulted(self):
        work = "CALLS = []\n\ndef consult(engine, cfg):\n    return cfg.get('seen')\n\ndef settle(engine, found):\n    CALLS.append(found)\n"
        with added(decisions=work):
            engine = mock.Mock()
            engine.store.all.return_value, engine.store.read.return_value = [], {}
            calls = importlib.import_module("workshop.features.decisions").CALLS
            with mock.patch("workshop.features.digest.consult", return_value=None), mock.patch("workshop.reconcile.consult", return_value=[]), mock.patch("workshop.followups.consult", return_value=[]), mock.patch("workshop.lead.consult_proposals", return_value=None):
                tick.ask_lead(engine, {})
                tick.ask_lead(engine, {"seen": ["x"]})
        self.assertEqual(calls, [["x"]])

    def test_a_tick_consults_outside_the_lock_and_settles_inside_it(self):
        work = """from ..launch import locked

SEEN = []


def free(engine):
    return bool(locked(engine.store.root, lambda: None))


def consult(engine, cfg):
    SEEN.append(("consult", free(engine), cfg["repos"]))
    return "x"


def settle(engine, found):
    SEEN.append(("settle", free(engine), found))
"""
        stubs = [mock.patch(f"workshop.tick.{name}", return_value=None) for name in ("name_check", "read_limits", "warm_tickets", "look_outcomes", "check_chat", "poll", "sync_checkouts", "score")]
        with added(worker=work, quiet="def consult(engine, cfg):\n    return 'unsettled'\n"):
            for stub in [*stubs, mock.patch("workshop.tick.warm_watched", return_value=set())]:
                stub.start()
                self.addCleanup(stub.stop)
            self.assertEqual(run("tick")[::2], (0, ""))
            seen = sys.modules["workshop.features.worker"].SEEN
        self.assertEqual(seen, [("consult", True, {}), ("settle", False, "x")])

    def test_doctor_prints_its_results_and_fails_on_a_failed_one(self):
        ill = "from ..doctor import Result\n\ndef doctor(cfg):\n    return [Result('ill', False, 'sick')]\n"

        def checked(cfg, *rest):
            found = [workshop.doctor.Result("today", True), *features.doctor_results(cfg)]
            for result in found:
                rest[-1](result)
            return found

        with added(health=ill), mock.patch("workshop.__main__.doctor", side_effect=checked):
            code, out, _ = run("doctor", "--no-launch")
        self.assertEqual((code, out.splitlines()), (1, ["ok   today", "FAIL ill: sick"]))

    def test_a_table_of_the_wrong_shape_names_its_file(self):
        for table, value in (("COMMANDS", '["a"]'), ("COMMANDS", '{"a": 1}'), ("COMMANDS", "None"), ("EVENTS", '{"a": 1}')):
            for command in ("help", "events", "status"):
                with self.subTest(f"{command} {table} = {value}"), added(odd=f"{table} = {value}\n"):
                    code, _, err = run(command)
                    self.assertEqual(code, 1)
                    self.assertIn(f"features/odd.py: {table} must be", err)

    def test_update_runs_with_a_broken_file_or_a_clash_and_loads_no_feature_file(self):
        for name, files in (("broken", {"bad": "import no_such_module\n"}), ("clash", {"one": ECHO, "two": ECHO})):
            loaded = []

            def updated(*_):
                loaded.extend(module for module in sys.modules if module.startswith("workshop.features."))
                return "updated"

            with self.subTest(name), added(**files), mock.patch.dict(sys.modules), mock.patch.dict(vars(features)), mock.patch("workshop.updates.update", side_effect=updated):
                for module in [module for module in sys.modules if module.startswith("workshop.features.")]:
                    del sys.modules[module]
                self.assertEqual(run("update")[:2], (0, "updated"))
                self.assertEqual(loaded, [])
                for command in ("tick", "board", "doctor", "status"):
                    code, _, err = run(command)
                    self.assertEqual(code, 1, command)
                    self.assertIn("features/", err, command)


def writes(name, *argv):
    """Whether the command changes a file in an empty state folder. The run lock is a file there too."""
    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder) / "config.toml"
        config.write_text("[repos]\n", encoding="utf-8")
        state = Path(folder) / "state"
        with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": str(state)}):
            run(name, *argv)
        return any(path.is_file() for path in state.rglob("*"))


class Reads(unittest.TestCase):
    def test_no_command_marked_as_reading_writes_state(self):
        for name, one in features.gather("COMMANDS", cli.COMMANDS, "__main__.py").items():
            if one.reads:
                with self.subTest(name):
                    self.assertFalse(writes(name, *["x"] * one.needs))

    def test_the_check_fails_on_a_command_that_writes(self):
        reads = ECHO.replace("1, echo)", "1, echo, reads=True)")
        act = 'locked(lambda: print("echo", *argv[1:]))'
        cases = (("prints", "print(argv)", False), ("logs", 'engine.store.note("r", "1", "unresolved", reason="x")', True), ("locks", "locked(lambda: None)", True))
        for name, body, expected in cases:
            with self.subTest(name), added(echo=reads.replace(act, body)):
                self.assertEqual(writes("echo", "x"), expected)


class ConfigErrors(unittest.TestCase):
    """Each bad value beats every one below it, and says the same words."""

    # Top level lines, then lines for each table, then what's said after the config's path.
    BAD = (
        ('comment_prefix = ""', {}, "comment_prefix in {path} can't be empty"),
        ("herdr_socket = 1", {}, "herdr_socket in {path} must be a path"),
        ("max_usd = -1", {}, "max_usd in {path} must be a number, 0 or more"),
        ("budget_stop = 1", {}, "budget_stop in {path} must be true or false"),
        ("prose_skill = 1", {}, "prose_skill in {path} must be a skill name, like say-less:prose"),
        ("update_checkouts = 1", {}, "update_checkouts in {path} must be true or false"),
        ("", {"repos.r": "qa_minutes = 0"}, "{path}: repos.r.qa_minutes must be a whole number, 1 or more"),
        ("", {"repos.r": "watch = 1"}, "{path}: repos.r.watch must be true or false"),
        ("quiet_minutes = 0", {}, "{path}: quiet_minutes must be a whole number, 1 or more"),
        ("", {"repos.r": "max_open_prs = -1"}, "{path}: repos.r.max_open_prs must be a whole number, 0 or more"),
        ("", {"lead": "name = 1"}, "{path}: lead.name must be text, and not blank"),
        ("", {"repos.r": "intents = 1"}, "{path}: repos.r.intents must be a folder path"),
        ("", {"throttle": "work_days = 1"}, "{path}: [throttle] work_days must be a list of days"),
        ("", {"github": "agent_token_file = 1"}, "{path}: github.agent_token_file must be a full path, or one from ~"),
    )

    def said(self, config):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.toml"
            path.write_text(config, encoding="utf-8")
            with mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(path), "XDG_STATE_HOME": folder}):
                return run("status"), str(path)

    def test_each_wins_over_the_ones_below_it(self):
        for first, (_, _, message) in enumerate(self.BAD):
            tables = {"repos.r": []}
            for _, extra, _ in self.BAD[first:]:
                for name, line in extra.items():
                    tables.setdefault(name, []).append(line)
            config = "\n".join([*(top for top, _, _ in self.BAD[first:]), *(line for name, lines in tables.items() for line in (f"[{name}]", *lines))])
            with self.subTest(message):
                (code, _, err), path = self.said(config)
                self.assertEqual((code, err), (1, f"workshop: {message.format(path=path)}"))

    def test_the_example_config_has_none(self):
        (code, _, err), _ = self.said((PLUGIN / "config.example.toml").read_text(encoding="utf-8"))
        self.assertEqual((code, err), (0, ""))


class Apart(unittest.TestCase):
    """In a new process, on a copy of the plugin where a test breaks it."""

    def python(self, root, *args, stdin="", **env):
        return subprocess.run([sys.executable, *args], input=stdin, capture_output=True, text=True, env=os.environ | {"PYTHONPATH": str(root)} | env, cwd=root)

    def test_the_store_and_the_events_import_no_feature_file(self):
        done = self.python(PLUGIN, "-c", "import sys, workshop.store, workshop.events, workshop.launch, workshop.tick, workshop.doctor, workshop.tools; print([m for m in sys.modules if m.startswith('workshop.features.')])")
        self.assertEqual(done.stdout.strip(), "[]", done.stderr)

    def test_the_guard_loads_feature_files_only_for_a_call_that_names_workshop(self):
        code = "import sys; from workshop.tools import refuses_acting; refuses_acting(sys.argv[1]); print(any(m.startswith('workshop.features.') for m in sys.modules))"
        for command, loads in (("git status", "False"), ("workshop status", "True")):
            done = self.python(PLUGIN, "-c", code, command)
            self.assertEqual(done.stdout.strip(), loads, done.stderr)

    def test_the_guard_still_refuses_where_a_feature_file_is_broken_or_clashes(self):
        for name, files in (("broken", {"digest": "def (\n"}), ("clash", {"one": ECHO, "two": ECHO})):
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                shutil.copytree(PLUGIN, root, ignore=shutil.ignore_patterns("__pycache__", "tests", "evals"), dirs_exist_ok=True)
                for stem, text in files.items():
                    (root / "workshop/features" / f"{stem}.py").write_text(text, encoding="utf-8")
                for command, code in (("workshop approve r/5", 2), ("git status", 0)):
                    call = {"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(root / ".herdr/worktrees/r")}
                    done = self.python(root, "-m", "workshop", "acting-guard", stdin=json.dumps(call), HOME=folder, XDG_STATE_HOME=folder)
                    self.assertEqual(done.returncode, code, done.stderr)
                    self.assertEqual("Refused" in done.stderr, code == 2)
                self.assertEqual(self.python(root, "-m", "workshop", "help", HOME=folder).returncode, 1)


if __name__ == "__main__":
    unittest.main()
