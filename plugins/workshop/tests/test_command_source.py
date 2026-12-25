import isolation  # noqa: F401
import contextlib
import io
import json
import os
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import __main__ as cli  # noqa: E402
from workshop.doctor import source_checks  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import CommandSource, bad_sources, make_source  # noqa: E402
from workshop.store import Store  # noqa: E402
from fakes import FakeTools  # noqa: E402
from cli_patch import cli_patch  # noqa: E402

# A stand-in script: `list` prints items.json minus the ids in claimed.txt, and every call is recorded in calls.txt.
SCRIPT = """#!/bin/sh
cd "$(dirname "$0")"
echo "$@" >> calls.txt
case "$1" in
  list) [ -f hang ] && sleep 30; python3 -c "
import json, os
claimed = open('claimed.txt').read().split() if os.path.exists('claimed.txt') else []
print(open('out.txt').read() if os.path.exists('out.txt') else json.dumps([i for i in json.load(open('items.json')) if i['id'] not in claimed]))" ;;
  claim) echo "$2" >> claimed.txt ;;
  close) if [ -f fail ]; then echo "no token" >&2; exit 3; fi ;;
esac
"""
ITEM = {"id": "err-42", "title": "Crash on save", "body": "Stack trace.", "labels": ["sentry"]}


class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.script = self.root / "feed.sh"
        self.script.write_text(SCRIPT)
        self.script.chmod(self.script.stat().st_mode | stat.S_IEXEC)
        (self.root / "items.json").write_text(json.dumps([ITEM]))
        self.intents = self.root / "intents"
        self.intents.mkdir()
        self.entry = {"provider": "command", "command": [str(self.script)], "trusted": True}
        self.repo = {"path": str(self.root), "sources": [self.entry, {"provider": "markdown", "intents": str(self.intents)}]}
        self.cfg = {"repos": {"r": self.repo}, "max_active": 9}
        tools = FakeTools(self.root)
        self.engine = Engine(tools, Store(self.root / "state"), lambda run: make_source(run.repo, self.repo, {}), mock.Mock(**{"hold_new.return_value": "", "hold_steps.return_value": "", "snapshot.return_value": {}}), clock=lambda: 1000.0)

    def calls(self):
        found = self.root / "calls.txt"
        return found.read_text().splitlines() if found.exists() else []

    def start_ready(self):
        skipped = {}
        with cli_patch("save_skipped", side_effect=skipped.update), cli_patch("running", return_value=[]), contextlib.redirect_stdout(io.StringIO()):
            cli.start_ready(self.engine, self.cfg)
        return {run.key: run for run in self.engine.store.all()}, skipped

    def source(self):
        return make_source("r", self.repo, {})

    def child(self):
        return self.source().child("cmd")

    def test_every_open_work_item_of_several_sources_has_the_claimed_ones(self):
        (self.intents / "claimed").mkdir()
        (self.intents / "claimed" / "dark-mode.md").write_text("# Dark mode\n\nAdd it.\n")
        source = make_source("r", self.repo, {})
        self.assertEqual([i.key for i in source.backlog()], ["cmd:err-42"])
        self.assertEqual([i.key for i in source.backlog(every=True)], ["cmd:err-42", "md:dark-mode"])
        self.assertEqual(source.failed, {})

    def test_a_claimed_item_is_open_until_its_close_goes_through(self):
        source, listed = self.source(), lambda: [(i.key, i.title, i.labels, i.queued) for i in source.backlog(every=True)]
        ready, claimed = ("cmd:err-42", "Crash on save", ["sentry"], True), ("cmd:err-42", "Crash on save", ["sentry"], False)
        self.assertEqual(listed(), [ready])
        source.claim("cmd:err-42")
        self.assertEqual((source.backlog(), listed()), ([], [claimed]))
        source.move("cmd:err-42", "dropped")
        self.assertEqual(listed(), [claimed])
        (self.root / "fail").touch()
        with self.assertRaises(ToolError):
            source.move("cmd:err-42", "merged")
        self.assertEqual(listed(), [claimed])
        (self.root / "fail").unlink()
        for _ in range(2):  # a retry can close it again
            source.move("cmd:err-42", "merged")
            self.assertEqual(listed(), [])
        self.assertEqual(source.get("cmd:err-42").body, "Stack trace.")
        (self.root / "claimed.txt").unlink()  # the script lists it again
        self.assertEqual(listed(), [ready])
        source.claim("cmd:err-42")
        self.assertEqual(listed(), [claimed])

    def test_a_saved_item_with_no_word_that_it_is_open_is_left_out(self):
        self.source().claim("cmd:err-42")
        for marker in self.child().saved.glob("*.open"):
            marker.unlink()
        self.assertEqual(self.source().backlog(every=True), [])

    def test_one_tick_lists_claims_and_starts_the_item_and_its_close_waits_for_the_merge(self):
        runs, skipped = self.start_ready()
        self.assertEqual((list(runs), skipped), (["cmd:err-42"], {}))
        self.assertEqual(runs["cmd:err-42"].branch, "workshop/cmd-err-42")
        self.assertIn("claim err-42", self.calls())
        source = self.source()
        source.finish("cmd:err-42")
        source.move("cmd:err-42", "review")
        source.move("cmd:err-42", "dropped")
        self.assertNotIn("close err-42", self.calls())
        source.move("cmd:err-42", "merged")
        self.assertEqual(self.calls().count("close err-42"), 1)

    def test_get_still_has_the_text_after_the_script_stops_listing_the_item(self):
        source = self.source()
        source.claim("cmd:err-42")
        self.assertEqual(source.ready(), [])
        work_item = source.get("cmd:err-42")
        self.assertEqual((work_item.title, work_item.body, source.labels("cmd:err-42")), ("Crash on save", "Stack trace.", ["sentry"]))
        source.claim("cmd:err-42")  # a --restart claims again, from the snapshot
        self.assertEqual(self.calls().count("claim err-42"), 2)
        with self.assertRaisesRegex(ToolError, "r source cmd: err-1 isn't listed"):
            source.get("cmd:err-1")

    def test_a_claimed_item_missing_from_the_listing_isnt_closed(self):
        self.start_ready()
        self.assertEqual(self.source().ready(), [])
        self.assertFalse(self.source().closed("cmd:err-42"))

    def test_bad_output_stops_with_an_error_naming_the_source(self):
        def one(**change):
            return json.dumps([{**ITEM, **change}])
        cases = {
            "didn't print JSON": "oops",
            "must print an array": json.dumps(ITEM),
            "item 1 needs an id": one(id=None),
            "item 1 needs an id, title": json.dumps([{"id": "a", "body": "b"}]),
            "item 1 needs an id, title and body, each text": one(title=7),
            "labels must be a list": one(labels="sentry"),
            "item 1's labels": one(labels=[1]),
            "must be 1 to 64": one(id="../x"),
            "must be 1 to 64 lower-case": one(id="-rf"),
            "must be 1 to 64 lower-case letters": one(id="a" * 65),
            "twice": json.dumps([ITEM, ITEM]),
        }
        for why, out in cases.items():
            with self.subTest(why):
                (self.root / "out.txt").write_text(out)
                with self.assertRaisesRegex(ToolError, f"r source cmd: list .*{why}"):
                    self.child().ready()

    def test_a_script_that_fails_or_hangs_or_is_missing_stops_with_an_error_naming_the_source(self):
        (self.root / "fail").write_text("")
        self.child().claim("err-42")
        with self.assertRaisesRegex(ToolError, "r source cmd: .*no token"):
            self.child().move("err-42", "merged")
        (self.root / "hang").write_text("")
        with mock.patch("workshop.sources.COMMAND_LIMIT", 0.2), self.assertRaisesRegex(ToolError, "r source cmd: .*ran past"):
            self.child().ready()
        self.script.unlink()
        with self.assertRaisesRegex(ToolError, "r source cmd: "):
            self.child().ready()

    def test_a_timeout_kills_what_the_script_started_too(self):
        (self.root / "hang").write_text("")
        self.script.write_text(SCRIPT.replace("sleep 30", "sleep 31.7"))  # a child of the shell, found by its odd length
        with mock.patch("workshop.sources.COMMAND_LIMIT", 0.5), self.assertRaisesRegex(ToolError, "ran past"):
            self.child().ready()
        for _ in range(50):
            if subprocess.run(["pgrep", "-f", "sleep 31.7"], capture_output=True).returncode != 0:
                break
            time.sleep(0.1)
        self.assertNotEqual(subprocess.run(["pgrep", "-f", "sleep 31.7"], capture_output=True).returncode, 0)

    def test_a_timeout_returns_on_time_when_a_descendant_left_the_group(self):
        (self.root / "hang").write_text("")
        self.script.write_text(SCRIPT.replace("sleep 30;", "{ setsid sh -c 'echo $$ > left.pid; exec sleep 6.43' & sleep 30.9; };"))
        self.addCleanup(self.stop_left)
        started = time.monotonic()
        with mock.patch("workshop.sources.COMMAND_LIMIT", 0.5), self.assertRaisesRegex(ToolError, "ran past"):
            self.child().ready()
        self.assertLess(time.monotonic() - started, 4)

    def stop_left(self):
        try:
            pid = int((self.root / "left.pid").read_text())
        except (OSError, ValueError):
            return
        if pid > 1:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)

    def test_stopping_the_one_it_started_leaves_a_sleep_from_outside_the_suite(self):
        outside = subprocess.Popen(["sleep", "47.1"])
        ours = subprocess.Popen(["sleep", "47.2"])
        self.addCleanup(outside.kill)
        self.addCleanup(ours.kill)
        (self.root / "left.pid").write_text(str(ours.pid))
        self.stop_left()
        ours.wait(timeout=5)
        self.assertIsNone(outside.poll())

    def test_an_interrupt_kills_what_the_script_started_too(self):
        (self.root / "hang").write_text("")
        self.script.write_text(SCRIPT.replace("sleep 30", "sleep 29.3"))
        real = subprocess.Popen.wait
        calls = []

        def interrupted(process, timeout=None):  # Ctrl-C while waiting, then the real wait for the kill
            calls.append(timeout)
            if len(calls) == 1:
                raise KeyboardInterrupt
            return real(process, timeout)

        with mock.patch("workshop.shell.subprocess.Popen.wait", interrupted), self.assertRaises(KeyboardInterrupt):
            self.child().ready()
        for _ in range(50):
            if subprocess.run(["pgrep", "-f", "sleep 29.3"], capture_output=True).returncode != 0:
                break
            time.sleep(0.1)
        self.assertNotEqual(subprocess.run(["pgrep", "-f", "sleep 29.3"], capture_output=True).returncode, 0)

    def test_a_bad_command_source_leaves_the_other_starting_and_says_why(self):
        (self.root / "out.txt").write_text("oops")
        (self.intents / "dark-mode.md").write_text("# Dark mode\n")
        runs, skipped = self.start_ready()
        self.assertEqual(list(runs), ["md:dark-mode"])
        self.assertIn("r source cmd: list didn't print JSON", skipped["r/cmd"])

    def test_items_are_refused_until_the_entry_is_trusted_and_override_starts_one(self):
        del self.entry["trusted"]
        self.repo["trusted"] = True  # the repo's own setting opts in nothing
        runs, skipped = self.start_ready()
        self.assertEqual(runs, {})
        self.assertRegex(skipped["r/cmd:err-42"], "other people's words.*trusted = true")
        self.assertEqual(self.source().guard("cmd:err-42", "cmd:other"), skipped["r/cmd:err-42"])
        run = self.engine.start("r", "cmd:err-42", self.root, "main", load("ticket"), self.source(), override=True)
        self.assertEqual(run.key, "cmd:err-42")

    def test_a_command_items_cant_be_edited_or_filed_into(self):
        source = self.source()
        with self.assertRaisesRegex(ToolError, "can't be edited"):
            source.rewrite("cmd:err-42", "x")
        with self.assertRaisesRegex(ToolError, "can't file work items"):
            self.source().create("t", "b")

    def test_config_that_cant_be_used_says_why(self):
        def entry(**change):
            return {"sources": [{**self.entry, **change}]}
        absent = {k: v for k, v in self.entry.items() if k != "command"}
        cases = (
            (entry(command=None), "needs command"), ({"sources": [absent]}, "needs command"), (entry(command="feed.sh"), "needs command"), (entry(command=["feed.sh"]), "full path"),
            (entry(command=["/x", 1]), "needs command"), (entry(trusted="false"), "trusted must be"), ({"source": "command"}, "provider in sources"),
        )
        for repo, why in cases:
            with self.subTest(why):
                self.assertIn(why, bad_sources("r", repo))
                self.assertIn(why, source_checks("r", repo, {})[0].detail)
        self.assertIn("r.sources: cmd", bad_sources("r", entry(command=["feed.sh"])))
        self.assertEqual(bad_sources("r", entry(command=["~/feed.sh", "-v"])), "")
        self.assertEqual(bad_sources("r", self.repo), "")

    def test_doctor_checks_a_command_source_on_its_own_line(self):
        self.assertEqual([(r.name, r.ok, r.note) for r in source_checks("r", self.repo, {})], [("r source cmd", True, "1 ready"), ("r source md", True, "0 ready")])
        (self.root / "out.txt").write_text("oops")
        bad = source_checks("r", self.repo, {})[0]
        self.assertEqual((bad.ok, bad.detail), (False, "r source cmd: list didn't print JSON"))

    def test_the_item_is_saved_outside_the_repo(self):
        source = CommandSource("r", "cmd", [str(self.script)])
        source.claim("err-42")
        self.assertEqual([p.name for p in source.saved.glob("*.json")], ["err-42.json"])
        self.assertFalse(str(source.saved).startswith(str(self.root)))
        with self.assertRaisesRegex(ToolError, "isn't an id"):
            source.claim("../x")


if __name__ == "__main__":
    unittest.main()
