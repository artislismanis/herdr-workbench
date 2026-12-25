import isolation  # noqa: F401
import fcntl
from collections import Counter
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import __main__ as cli  # noqa: E402
from workshop import launch  # noqa: E402
from workshop.launch import HOLDER, QUEUE, busy, locked, unlocked  # noqa: E402
from workshop.shell import Offline, ToolError  # noqa: E402
from workshop.tools import HeadMoved  # noqa: E402
from workshop.engine_base import CI_SETTLE  # noqa: E402
from workshop.merging import Updating, merge  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
import test_cli  # noqa: E402

PLUGIN = str(Path(__file__).resolve().parents[1])
WAITER = """
import sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from workshop.launch import locked
root, number = Path(sys.argv[2]), sys.argv[3]
print("asking", flush=True)
locked(root, lambda: open(root / "order", "a").write(number + "\\n"), 60)
"""


class Queue(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def entry(self, name, alive):
        (self.root / QUEUE).mkdir(exist_ok=True)
        file = (self.root / QUEUE / name).open("w")
        self.addCleanup(file.close)
        if alive:
            fcntl.flock(file, fcntl.LOCK_EX)

    def test_eight_commands_in_separate_processes_get_the_lock_in_the_order_they_asked(self):
        hold = (self.root / "lock").open("w")
        fcntl.flock(hold, fcntl.LOCK_EX)
        children = []
        for number in range(8):
            child = subprocess.Popen([sys.executable, "-c", WAITER, PLUGIN, str(self.root), str(number)], stdout=subprocess.PIPE, text=True)
            children.append(child)
            child.stdout.readline()
            time.sleep(0.4)  # asked before the next starts, and the old lock polls every 0.2s
        hold.close()
        for child in children:
            self.assertEqual(child.wait(timeout=60), 0)
        self.assertEqual((self.root / "order").read_text().split(), [str(n) for n in range(8)])

    def test_a_try_that_doesnt_wait_never_goes_ahead_of_one_that_does(self):
        self.entry("00000000000000000001-1", alive=True)
        self.assertFalse(locked(self.root, lambda: None))

    def test_a_waiter_that_was_killed_holds_up_none_behind_it(self):
        self.entry("00000000000000000001-1", alive=False)
        done = []
        self.assertTrue(locked(self.root, lambda: done.append(1), 2))
        self.assertEqual(done, [1])
        self.assertEqual(list((self.root / QUEUE).glob("[0-9]*")), [])

    def test_a_waiter_that_gives_up_leaves_the_line(self):
        hold = (self.root / "lock").open("w")
        self.addCleanup(hold.close)
        fcntl.flock(hold, fcntl.LOCK_EX)
        self.assertFalse(locked(self.root, lambda: None, 0.3))
        self.assertEqual(list((self.root / QUEUE).glob("[0-9]*")), [])

    def test_a_command_that_waits_says_who_holds_the_lock_and_for_how_long(self):
        started = threading.Event()
        holding = threading.Thread(target=lambda: locked(self.root, lambda: (started.set(), time.sleep(0.8)), 0, "merge https://github.com/o/r/pull/9"))
        holding.start()
        started.wait()
        said = []
        self.assertTrue(locked(self.root, lambda: None, 5, "reject r/1", said.append))
        holding.join()
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0], r"held for merge https://github.com/o/r/pull/9 for \d+s")

    def test_where_the_holder_is_unknown_or_gone_it_says_only_that_workshop_is_busy(self):
        self.assertEqual(busy(self.root), "Workshop is busy.")
        gone = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True).stdout.strip()
        (self.root / HOLDER).write_text('{"pid": %s, "what": "merge x", "since": 1}' % gone)
        self.assertEqual(busy(self.root), "Workshop is busy.")

    def test_the_error_for_giving_up_names_the_holder(self):
        hold = (self.root / "lock").open("w")
        self.addCleanup(hold.close)
        fcntl.flock(hold, fcntl.LOCK_EX)
        (self.root / HOLDER).write_text('{"pid": %d, "what": "tick", "since": %f}' % (os.getpid(), time.time() - 5))
        with cli_patch("PATIENCE", 0.3), self.assertRaisesRegex(ToolError, r"stayed busy.*held for tick for \d+s"):
            launch.waited(self.root, lambda: None)

    def test_letting_go_of_the_lock_lets_another_command_run_and_takes_a_turn_after(self):
        seen = []

        def work():
            with unlocked():
                seen.append(locked(self.root, lambda: None))
            seen.append(locked(self.root, lambda: None))

        locked(self.root, work)
        self.assertEqual(seen, [True, False])


class Pause(test_cli.DraftCase):
    """The tick waits inside its merge of a draft with the lock let go, and looks again once it has it back."""

    def merge(self, sha="head1234"):
        with cli_patch("repo_of", return_value=("r", "9")), mock.patch("workshop.merging.hold_stack", return_value=("", "")):
            return merge(self.engine, {"repos": {"r": {"path": "/clone", "merge": "admin"}}}, self.URL, sha, tick={self.URL: sha})

    def waited(self):
        return sum(call.args[0] for call in self.engine.wait.call_args_list)

    def leaving_draft_shows(self, *after):
        """The checks as they were before mark_ready, then as each read after it finds them."""
        before = [{"name": "ci", "state": "SUCCESS", "link": ""}]
        reads = iter([before])
        self.engine.tools.checks.side_effect = lambda url: ("head1234", next(reads, list(after)))

    def test_a_check_that_leaving_draft_starts_holds_the_merge(self):
        green, evals = {"name": "ci", "state": "SUCCESS", "link": ""}, {"name": "evals", "state": "IN_PROGRESS", "link": ""}
        rerun = green | {"state": "QUEUED"}
        for after, names in (([green, evals], ["ci", "evals"]), ([rerun], ["ci"]), ([green, evals | {"state": "SUCCESS"}], ["ci", "evals"]), ([green | {"state": "FAILURE"}], ["ci"])):
            with self.subTest(after=after):
                self.setUp()
                self.leaving_draft_shows(*after)
                said = self.merge()
                self.assertIsInstance(said, Updating)
                self.assertIn("It merges once they pass.", said)
                self.engine.tools.merge.assert_not_called()
                name, saved = self.engine.store.write.call_args.args
                entry = {"approved": "head1234", "from": "head1234", "base": "base1", "branch": "main", "checks": names, "since": 1000.0, "rounds": 0, "run": "", "ready": True, "tick": True}
                self.assertEqual((name, saved[self.URL]), ("merging.json", entry))

    def test_a_required_check_that_leaving_draft_does_not_start_holds_the_merge(self):
        self.engine.tools.required_checks.return_value = ["test"]
        with self.assertRaisesRegex(ToolError, "requires test, not started yet"):
            self.merge()
        self.engine.tools.merge.assert_not_called()

    def test_with_no_check_started_it_waits_briefly_and_merges_in_the_same_call(self):
        self.merge()
        self.assertTrue(0 < self.waited() <= CI_SETTLE)
        self.engine.tools.merge.assert_called_once_with(self.URL, True, "head1234")
        self.engine.store.write.assert_any_call("checkouts-merged.json", {"r": 1000.0})
        self.assertNotIn("merging.json", [c.args[0] for c in self.engine.store.write.call_args_list])

    def test_a_push_during_the_wait_is_refused(self):
        heads = iter(["head1234"])
        self.engine.tools.checks.side_effect = lambda url: (next(heads, "pushed99"), [])
        with self.assertRaises(HeadMoved):
            self.merge()
        self.engine.tools.merge.assert_not_called()

    def test_checks_that_cant_be_read_during_the_wait_stop_the_merge(self):
        self.engine.tools.checks.side_effect = [("head1234", []), Offline("no network")]
        with self.assertRaises(Offline):
            self.merge()
        self.engine.tools.merge.assert_not_called()

    def test_the_base_moving_during_the_wait_brings_it_up_to_date(self):
        current = self.engine.tools.against_base.return_value
        self.engine.tools.against_base.side_effect = [current, current | {"behind": 1}]
        self.merge()
        self.engine.tools.merge.assert_not_called()
        self.engine.tools.update_branch.assert_called_once_with(self.URL, "head1234")

    def test_the_lock_is_let_go_for_the_wait_only(self):
        order = []
        self.engine.wait.side_effect = lambda seconds: order.append("wait")
        with mock.patch("workshop.merging.unlocked") as pause:
            pause.return_value.__enter__.side_effect = lambda: order.append("let go")
            pause.return_value.__exit__.side_effect = lambda *a: order.append("took back")
            self.merge()
        self.assertEqual(order[0], "let go")
        self.assertEqual(order[-1], "took back")
        self.assertIn("wait", order)

    def test_a_pr_merged_meanwhile_is_not_merged_or_landed_again(self):
        self.engine.tools.pr_state.side_effect = [{"isDraft": True, "reviewDecision": "", "state": "OPEN", "baseRefName": "main"}, {"state": "MERGED", "baseRefName": "main"}]
        said = self.merge()
        self.assertIn("merged meanwhile", said)
        self.assertNotIsInstance(said, Updating)
        self.engine.tools.merge.assert_not_called()
        self.engine.land.assert_not_called()

    def test_a_pr_closed_meanwhile_is_refused(self):
        self.engine.tools.pr_state.side_effect = [{"isDraft": True, "reviewDecision": "", "state": "OPEN", "baseRefName": "main"}, {"state": "CLOSED", "baseRefName": "main"}]
        with self.assertRaisesRegex(ToolError, "closed while it waited"):
            self.merge()
        self.engine.tools.merge.assert_not_called()

    def meanwhile(self, change):
        """Runs the merge with change made at the moment the lock is let go, and no wait."""
        with mock.patch("workshop.merging.unlocked") as pause, mock.patch("workshop.merging.ready_checks", return_value=[]):
            pause.return_value.__enter__.side_effect = change
            return self.merge()

    def test_a_push_meanwhile_is_refused(self):
        pushed = lambda: setattr(self.engine.tools.checks, "return_value", ("pushed99", []))  # noqa: E731
        with self.assertRaises(HeadMoved):
            self.meanwhile(pushed)
        self.engine.tools.merge.assert_not_called()

    def test_a_go_another_command_started_meanwhile_is_waited_for(self):
        entry = {"approved": "head1234", "from": "head1234", "base": "base1", "branch": "main", "checks": ["ci"], "since": 1000.0, "rounds": 0, "run": "", "ready": True}
        said = self.meanwhile(lambda: setattr(self.engine.store.read, "return_value", {self.URL: entry}))
        self.assertIsInstance(said, Updating)
        self.engine.tools.merge.assert_not_called()


class Several(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_a_word_after_a_link_that_is_no_link_is_its_sha(self):
        asks = cli.merge_asks(["https://x/pull/1", "abc1234", "https://x/pull/2", "https://x/pull/3", "def5678"])
        self.assertEqual(asks, [("https://x/pull/1", "abc1234"), ("https://x/pull/2", ""), ("https://x/pull/3", "def5678")])

    def test_each_item_takes_its_own_turn_in_the_order_given(self):
        turns, between = [], []

        def act(item):
            turns.append(item)
            between.append(locked(self.root, lambda: None))  # free again between items, so a command that asked meanwhile runs

        self.assertEqual(cli.each(self.root, "start", ["12", "13"], act), 0)
        self.assertEqual(turns, ["12", "13"])
        self.assertEqual(between, [False, False])  # still held while an item runs
        self.assertTrue(locked(self.root, lambda: None))

    def test_one_that_fails_is_named_and_the_rest_still_run(self):
        ran = []

        def act(item):
            if item == "13":
                raise ToolError("no such work item")
            ran.append(item)

        with mock.patch("sys.stderr") as err:
            self.assertEqual(cli.each(self.root, "start", ["12", "13", "14"], act), 1)
        self.assertEqual(ran, ["12", "14"])
        self.assertIn("workshop: 13: no such work item", "".join(c.args[0] for c in err.write.call_args_list))

    def test_start_takes_several_work_items_and_merge_several_prs(self):
        engine, begun, merged = mock.Mock(), [], []
        with mock.patch.object(cli, "state_root", return_value=self.root), mock.patch.object(cli, "Engine", return_value=engine), \
                mock.patch.object(cli, "config", return_value={"repos": {}}), mock.patch.object(cli.Path, "exists", return_value=True), \
                mock.patch.object(cli, "begin", side_effect=lambda e, c, repo, key, o, r: begun.append((repo, key, o, r))), \
                mock.patch.object(cli, "merge", side_effect=lambda e, c, url, sha: merged.append((url, sha)) or "ok"), \
                mock.patch.object(cli, "Tools"), mock.patch.object(cli, "Store"), mock.patch.object(cli, "Throttle"):
            self.assertEqual(cli.main(["start", "r", "12", "13", "--over-cap"]), 0)
            self.assertEqual(cli.main(["merge", "https://x/pull/1", "abc1234", "https://x/pull/2"]), 0)
        self.assertEqual(begun, [("r", "12", True, False), ("r", "13", True, False)])
        self.assertEqual(merged, [("https://x/pull/1", "abc1234"), ("https://x/pull/2", "")])


class TickWaits(unittest.TestCase):
    def test_a_tick_that_waited_reads_again_under_the_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hold = (root / "lock").open("w")
            fcntl.flock(hold, fcntl.LOCK_EX)
            threading.Timer(0.4, hold.close).start()
            engine = mock.Mock()
            engine.tools.reads = Counter()
            engine.store.read.return_value = {}
            engine.store.all.return_value = []
            with cli_patch("name_check", return_value=False), cli_patch("read_limits"), cli_patch("warm_work_items"), cli_patch("warm_watched", return_value={}), \
                    cli_patch("look_outcomes", return_value=[]), cli_patch("consult_lead", return_value=[]), cli_patch("check_chat"), cli_patch("poll"), mock.patch("workshop.tick.score"), \
                    cli_patch("tick") as ticked, mock.patch("workshop.workstream_lead.collect"):
                cli.timed_tick(engine, {"repos": {}}, root)
        ticked.assert_called_once()
        engine.tools.cool.assert_called_once()
