import isolation  # noqa: F401
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import tick, tools  # noqa: E402
from workshop.shell import Unanswered  # noqa: E402
from workshop.store import HERDR, Store  # noqa: E402
from workshop.tools import Tools  # noqa: E402


class NoticeKept(unittest.TestCase):
    def test_a_refresh_that_asks_herdr_nothing_keeps_the_notice(self):
        store = Store(Path(tempfile.mkdtemp()))
        store.write(HERDR, {"reason": "herdr agent get ran past 10 seconds"})  # the last tick's
        tick.advance_talks(mock.Mock(store=store, tools=Tools()))  # `workshop refresh` with no talk open: no lookup is made
        self.assertEqual(store.read(HERDR).get("reason"), "herdr agent get ran past 10 seconds")

    def test_a_lookup_the_pr_watch_makes_late_in_a_tick_is_told_too(self):
        store, tool = Store(Path(tempfile.mkdtemp())), Tools()

        def watch(*_):
            with self.assertRaises(Unanswered):
                tool.agent_status("a")  # as watch_facts asks

        steps = {name: mock.DEFAULT for name in ("ask_lead", "check_work_items", "check_approvals", "finish_merges", "forget_updates", "restack_all", "check_outcomes", "check_chat", "start_ready", "start_sweeps")}
        with mock.patch.multiple(tick, **steps), mock.patch.object(tick, "watch_prs", watch), mock.patch.object(tools, "herdr_run", side_effect=subprocess.TimeoutExpired("herdr", 10)), mock.patch.object(tools.time, "sleep"):
            tick.tick(mock.Mock(store=store, tools=tool), {"repos": {}})
        self.assertIn("ran past", store.read(HERDR).get("reason", ""))

    def test_a_refresh_with_an_open_talk_and_a_silent_herdr_tells_the_board(self):
        store, tool = Store(Path(tempfile.mkdtemp())), Tools()
        talk = mock.Mock(stands="working", phase="prompted", current={"interactive": True})

        def advance(run):
            with self.assertRaises(Unanswered):
                tool.agent_status("a")

        engine = mock.Mock(store=mock.Mock(all=lambda: [talk], read=store.read, write=store.write), tools=tool)
        engine.advance.side_effect = advance
        with mock.patch.object(tools, "herdr_run", side_effect=subprocess.TimeoutExpired("herdr", 10)), mock.patch.object(tools.time, "sleep"):
            tick.advance_talks(engine)
        self.assertIn("ran past", store.read(HERDR).get("reason", ""))

    def test_a_whole_tick_that_asks_herdr_nothing_clears_the_notice(self):
        store = Store(Path(tempfile.mkdtemp()))
        store.write(HERDR, {"reason": "herdr agent get ran past 10 seconds"})
        steps = {name: mock.DEFAULT for name in ("ask_lead", "check_work_items", "check_approvals", "finish_merges", "forget_updates", "restack_all", "watch_prs", "check_outcomes", "check_chat", "start_ready", "start_sweeps")}
        with mock.patch.multiple(tick, **steps):
            tick.tick(mock.Mock(store=store, tools=Tools()), {"repos": {}})
        self.assertEqual(store.read(HERDR).get("reason"), "")


if __name__ == "__main__":
    unittest.main()
