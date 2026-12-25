import isolation  # noqa: F401
import contextlib
import io
import json
import os
import pty
import random
import select
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from dataclasses import fields
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from board_fakes import run as made  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402
from test_updates import GREEN, Clone  # noqa: E402
from workshop import store as store_module  # noqa: E402
from workshop import tick, tools, updates  # noqa: E402
from workshop.__main__ import main  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import FORMAT, Run, Store, UnknownFormat, write_json  # noqa: E402

URL = "https://github.com/o/r/pull/9"
ODD = (None, "1", "", 0, -1, 1.5, 1.0, True, [], {}, FORMAT + 1, 10**30)


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / "intents").mkdir()
        (root / "intents" / "T.md").write_text("# A work item\n", encoding="utf-8")
        (root / "config.toml").write_text(f'[repos.r]\npath = "{root}"\nsource = "markdown"\nintents = "{root}/intents"\n', encoding="utf-8")
        self.env = {"WORKSHOP_CONFIG": str(root / "config.toml"), "XDG_STATE_HOME": str(root / "state")}
        self.store = Store(root / "state" / "workshop")

    def rewrite(self, key="1", **changed):
        """Saves a run, then changes its file as another version would."""
        path = self.store.path("r", key)
        if not path.exists():
            self.store.save(made(key))
        write_json(path, json.loads(path.read_text(encoding="utf-8")) | changed)
        return path

    def error(self, path, found=FORMAT + 1):
        return f"{path} has run format {found!r}, which this workshop doesn't know. Run `workshop update`."

    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def files(self):
        return {path.name: path.read_bytes() for path in (self.store.root / "runs").glob("*.json")}


class Files(Case):
    def test_a_file_with_no_number_loads_and_gains_one_on_its_next_save(self):
        path = self.rewrite()
        old = json.loads(path.read_text(encoding="utf-8"))
        del old["format"]
        write_json(path, old)
        self.store.save(self.store.load("r", "1"))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), old | {"format": FORMAT})

    def test_a_run_read_in_an_older_format_is_saved_in_this_one(self):
        path = self.rewrite()
        with mock.patch.object(store_module, "FORMAT", FORMAT + 1):
            self.store.save(self.store.load("r", "1"))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["format"], FORMAT + 1)

    def test_a_field_that_is_gone_is_skipped_where_the_number_is_known(self):
        self.rewrite(gone="x")
        self.assertEqual(self.store.load("r", "1"), made())

    def test_a_number_this_version_does_not_know_is_refused_with_the_path(self):
        for found in ODD:
            with self.subTest(found=found), self.assertRaises(UnknownFormat) as refused:
                self.store.load("r", self.rewrite(format=found).stem.removeprefix("r--"))
            self.assertEqual(str(refused.exception), self.error(self.store.path("r", "1"), found))

    def test_a_folder_moved_in_part_is_refused_whichever_file_is_first(self):
        for moved, other in (("1", "2"), ("2", "1")):
            with self.subTest(moved=moved):
                self.rewrite(other, format=FORMAT)
                path = self.rewrite(moved, format=FORMAT + 1)
                with self.assertRaisesRegex(UnknownFormat, path.name):
                    self.store.all()

    def test_a_broken_file_is_replaced_and_a_note_beside_a_newer_one_is_kept(self):
        for text in ("{", "[]"):
            self.store.path("r", "1").write_text(text, encoding="utf-8")
            self.store.save(made())
            self.assertEqual(self.store.load("r", "1"), made())
        self.rewrite(format=FORMAT + 1)
        self.store.note("r", "1", "check_failed", reason="x")
        self.assertEqual(self.store.history()[-1]["reason"], "x")

    def test_a_newer_file_frees_no_run_folder(self):
        for key in ("1", "2"):
            self.rewrite(key, landed="merged", pr=URL)
        self.rewrite("2", format=FORMAT + 1)
        self.assertEqual(tools._checks_over(self.store.root), {"r--1"})


class Always(Case):
    """Each rule on inputs made from a fixed seed."""

    def test_a_saved_run_loads_as_the_same_run_with_this_number(self):
        rng = random.Random(1196)
        makers = {
            "str": lambda: "".join(rng.choices("a \"\\\n/é😀{}", k=rng.randrange(6))),
            "bool": lambda: rng.random() < 0.5,
            "int": lambda: rng.randrange(-5, 10**6),
            "float": lambda: rng.uniform(0, 2e9),
        }
        plain = [(f.name, makers[kind]) for f in fields(Run) if (kind := getattr(f.type, "__name__", f.type)) in makers and f.name not in ("repo", "key", "folder")]
        self.assertGreater(len(plain), 50)
        for _ in range(100):
            run = made(str(rng.randrange(9)))
            for name, make in rng.sample(plain, 20):
                setattr(run, name, make())
            self.store.save(run)
            self.assertEqual(self.store.load("r", run.key), run)
            self.assertEqual(json.loads(self.store.path("r", run.key).read_text(encoding="utf-8"))["format"], FORMAT)

    def test_no_save_ever_writes_over_a_higher_number(self):
        rng = random.Random(1196)
        for _ in range(100):
            run = made(str(rng.randrange(9)), stands=rng.choice(("working", "stop", "finished")))
            with contextlib.suppress(UnknownFormat):
                self.store.save(run)  # loaded or made before the file turns newer
            self.rewrite(run.key, format=FORMAT + rng.randrange(1, 10**rng.randrange(1, 20)), status=rng.choice(("working", "ended")))
            before = self.files()
            with self.assertRaises(UnknownFormat):
                self.store.save(run)
            self.assertEqual(self.files(), before)


class Commands(Case):
    def test_status_gives_one_line_and_exits_1(self):
        path = self.rewrite(format=FORMAT + 1)
        self.assertEqual(self.main("status"), (1, "", f"workshop: {self.error(path)}\n"))

    def test_doctor_help_and_events_still_run(self):
        self.rewrite(format=FORMAT + 1)
        with cli_patch("show_doctor", return_value=0):
            self.assertEqual([self.main(command)[0] for command in ("doctor", "help", "events")], [0, 0, 0])

    def acts(self, *argv):
        """What the command starts or merges, with the network left out."""
        with cli_patch("begin") as begin, cli_patch("merge") as merge, cli_patch("finish_merges") as finish, mock.patch.object(tick, "name_check", return_value=False), mock.patch.object(tick, "read_limits"), mock.patch.object(tick, "poll"), mock.patch.object(tick, "sync_checkouts"):
            begin.return_value = made("T")
            said = self.main(*argv)
        return said, begin.called, merge.called or finish.called

    def test_a_tick_a_start_and_a_merge_act_only_where_every_number_is_known(self):
        self.rewrite("1", stands="finished")
        for argv, starts, merges in ((("tick",), True, True), (("start", "r", "T"), True, False), (("merge", URL), False, True)):
            with self.subTest(argv=argv):
                path = self.rewrite("1", format=FORMAT)
                said, *acted = self.acts(*argv)
                self.assertEqual(acted, [starts, merges], said)
                self.rewrite("1", format=FORMAT + 1)
                before = self.files()
                (code, _, err), *acted = self.acts(*argv)
                self.assertEqual((code, acted, self.files()), (1, [False, False], before))
                self.assertIn(self.error(path), err)
                self.assertEqual(len(err.splitlines()), 1)

    def test_a_file_that_turns_newer_while_a_command_waits_for_the_lock_stops_it(self):
        for argv, name in ((("start", "r", "T"), "begin"), (("merge", URL), "merge"), (("pr", URL), "begin_review")):
            path = self.rewrite("1", format=FORMAT)

            def turn(root, work, what=""):
                self.rewrite("1", format=FORMAT + 1)
                work()

            with self.subTest(argv=argv), cli_patch("take_turn", side_effect=turn), cli_patch(name) as act:
                code, _, err = self.main(*argv)
                self.assertEqual(code, 1)
                self.assertIn(self.error(path), err)
                act.assert_not_called()


class Install(Clone):
    """`workshop update` and the install of the tick, on a throwaway clone."""

    def setUp(self):
        super().setUp()
        write_json(self.store.path("r", "1"), {"format": FORMAT + 1})

    def test_update_passes_over_a_newer_file_but_not_an_agent_at_work(self):
        self.store.save(made("2", agent="a"))
        new = self.merge()
        self.tools.agent_status.return_value = "working"
        with self.assertRaisesRegex(ToolError, "r/2 has an agent at work"):
            self.update()
        self.tools.agent_status.return_value = "idle"
        self.update()
        self.assertEqual(self.head(self.clone), new)

    def test_a_tick_that_meets_a_newer_file_still_installs(self):
        new = self.merge()
        fake = FakeTools(self.root)
        fake.commit_checks = lambda repo, sha: GREEN
        engine = Engine(fake, self.store, lambda run: FakeSource(), FakeThrottle(), lambda: 1000.0)
        with mock.patch.multiple(updates, CHECKOUT=self.clone, LINK=self.link), mock.patch.object(tick, "read_limits"), mock.patch.object(tick, "tick") as work:
            with self.assertRaises(UnknownFormat):
                tick.timed_tick(engine, {"repos": {}, "lead": {"act": ["install"]}}, self.store.root)
        work.assert_not_called()
        self.assertEqual(self.head(self.clone), new)


class BoardPane(Case):
    """The real board on a terminal of its own."""

    def open(self):
        self.screen, inside = pty.openpty()
        self.addCleanup(os.close, self.screen)
        self.addCleanup(os.close, inside)
        termios.tcsetwinsize(inside, (40, 160))
        self.inside, self.before, self.text = inside, termios.tcgetattr(inside), ""
        self.board = subprocess.Popen([sys.executable, "-m", "workshop", "board"], cwd=Path(__file__).resolve().parents[1], env=os.environ | self.env | {"TERM": "xterm-256color"}, stdin=inside, stdout=inside, stderr=inside, start_new_session=True)
        self.addCleanup(self.board.wait)
        self.addCleanup(self.board.kill)

    def wait_for(self, words):
        end = time.monotonic() + 30
        while words not in self.text:
            self.assertGreater(end, time.monotonic(), self.text[-2000:])
            if select.select([self.screen], [], [], 0.2)[0]:
                self.text += os.read(self.screen, 65536).decode(errors="replace")

    def closes_on_a_key(self, path):
        self.wait_for("Press any key to close this.")
        self.assertIn(self.error(path), self.text)
        self.assertNotIn("Traceback", self.text)
        with self.assertRaises(subprocess.TimeoutExpired):
            self.board.wait(1)
        os.write(self.screen, b"x")
        self.assertEqual(self.board.wait(10), 1)
        self.assertEqual(termios.tcgetattr(self.inside), self.before)

    def test_it_says_why_it_will_not_open_until_a_key(self):
        path = self.rewrite(format=FORMAT + 1)
        self.open()
        self.closes_on_a_key(path)

    def test_an_open_one_closes_when_a_file_turns_newer(self):
        self.rewrite("KEY-1")
        self.open()
        self.wait_for("KEY-1")
        path = self.rewrite("KEY-1", format=FORMAT + 1)
        self.closes_on_a_key(path)
        self.assertIn("\x1b[?1049l", self.text)  # back from the full screen


if __name__ == "__main__":
    unittest.main()
