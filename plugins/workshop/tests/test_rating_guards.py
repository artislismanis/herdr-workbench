import isolation  # noqa: F401
import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

import test_rating
from cli_patch import cli_patch_multiple
from fakes import rates
from workshop import tick
from workshop.doctor import rating_labels_made
from workshop.engine import Park
from workshop.launch import begin, rate
from workshop.rating import Unrated
from workshop.shell import ToolError
from workshop.sources import GitHubSource, Item, MarkdownSource, MultiSource, PrepareSource, rating_labels
from workshop.store import UNRATED, Run
from workshop.tools import UsageLimit


class Proof(unittest.TestCase):
    CFG = {"repos": {"r": {"path": "/x"}}, "max_active": 9}
    setUp = test_rating.Rating.setUp
    start = test_rating.Rating.start

    def rows(self):
        return self.engine.store.read(UNRATED)

    def down(self, failed=None):
        self.engine.tools.claude.side_effect = failed or ToolError("down")

    def rate_fails(self, key):
        with self.assertRaises(Unrated):
            rate(self.engine, self.CFG, "r", key, patient=True)

    def tick(self, queue=None, **patches):
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        self.ticket.held.return_value = []
        if queue is not None:
            self.ticket.ready.side_effect = lambda: list(queue)
        self.engine.start.reset_mock()
        with cli_patch_multiple(save_skipped=mock.Mock(), running=mock.Mock(return_value=[])), mock.patch("workshop.tick.ticket_pipeline"), contextlib.redirect_stdout(io.StringIO()):
            tick.start_ready(self.engine, self.CFG)
        return [made.args[1] for made in self.engine.start.call_args_list]

    def test_408_a_folder_ticket_is_not_read_in_the_pause(self):
        self.ticket.__class__ = MarkdownSource
        self.down()
        self.tick(["7", "8"])
        self.assertEqual(self.engine.tools.claude.call_count, 1)

    def test_433_no_second_row_before_a_usage_limit_resets(self):
        self.down(UsageLimit("limit", 10000.0))
        self.rate_fails("7")
        self.engine.clock.return_value = 2000.0
        self.rate_fails("8")
        self.assertEqual(list(self.rows()), ["r/7"])

    def test_435_a_paused_folder_ticket_gets_no_row(self):
        self.ticket.__class__ = MarkdownSource
        self.down()
        self.tick(["7", "8"])
        self.assertEqual(list(self.rows()), ["r/7"])

    def test_471_the_reason_follows_the_labels(self):
        self.down()
        self.tick(["7"])
        self.held.append("size-s")
        self.tick(["7"])
        self.assertNotIn("no size", self.rows()["r/7"]["why"])

    def test_472_the_reason_names_a_clash(self):
        self.held.append("size-s")
        self.down()
        self.tick(["7"])
        self.held.append("size-m")
        self.tick(["7"])
        self.assertIn("two size labels", self.rows()["r/7"]["why"])

    def test_624_a_row_goes_once_its_later_queued_ticket_leaves(self):
        self.down()
        with self.assertRaises(Park):
            begin(self.engine, self.CFG, "r", "7")
        for queued in (False, True, False):
            self.ticket.backlog.side_effect = lambda queued=queued: [Item("7", "T", [], queued, "")]
            tick.clear_unrated(self.engine, self.CFG)
        self.assertNotIn("r/7", self.rows())

    def test_626_a_source_that_failed_to_list_keeps_its_rows(self):
        self.down()
        self.rate_fails("7")
        self.ticket.__class__ = MultiSource
        self.ticket.failed = {"gh": "down"}
        child = mock.Mock()
        child.closed.return_value = False
        self.ticket.owner.side_effect = lambda key: (child, key)
        self.ticket.backlog.side_effect = lambda: []
        self.ticket.ready.side_effect = lambda: []
        tick.clear_unrated(self.engine, self.CFG)
        self.assertIn("r/7", self.rows())

    def test_705_the_rated_ticket_left_the_queue(self):
        queue = ["7"]
        self.engine.tools.claude.side_effect = lambda *a, **k: (queue.clear(), rates(*a, **k))[1]
        self.assertEqual(self.tick(queue), [])

    def test_711_a_hold_that_appeared_during_the_read(self):
        held = []
        self.engine.tools.claude.side_effect = lambda *a, **k: (held.append("too many open PRs"), rates(*a, **k))[1]
        with mock.patch("workshop.tick.open_prs_held", lambda *a: held[0] if held else ""):
            self.assertEqual(self.tick(["7"]), [])

    def test_276_a_label_in_another_case_is_not_copied(self):
        made = []
        with mock.patch("workshop.sources.run", side_effect=lambda *a, **k: made.append(a) or "u/12"), mock.patch("workshop.sources.run_json", return_value={"labels": [{"name": "Size-L"}]}):
            GitHubSource(Path("/x"), "ai").hand_on_new("7", "", "T", "B", ["size-l"])
        [create] = [a for a in made if a[1:3] == ("issue", "create")]
        self.assertNotIn("Size-L", create)

    def test_1181_a_named_size_in_another_case_counts(self):
        self.assertEqual(rating_labels({}, "T", "B", lambda kind, ticket: "L", ["Size-S", "risk-low"]), ["Size-S", "risk-low"])

    def test_1183_a_named_risk_in_another_case_counts(self):
        self.assertEqual(rating_labels({}, "T", "B", lambda kind, ticket: "low", ["size-s", "Risk-High"]), ["size-s", "Risk-High"])

    def test_445_a_row_goes_as_soon_as_a_start_succeeds(self):
        self.down()
        with self.assertRaises(Park):
            begin(self.engine, self.CFG, "r", "7")
        self.engine.tools.claude.side_effect = rates
        begin(self.engine, self.CFG, "r", "7")
        self.assertNotIn("r/7", self.rows())

    def test_exists_the_row_of_a_ticket_with_a_run_goes(self):
        self.down()
        with self.assertRaises(Park):
            rate(self.engine, self.CFG, "r", "7")
        self.engine.store.save(Run("r", "7", "/x", "main", {"name": "ticket", "steps": []}))
        self.ticket.backlog.side_effect = lambda: []
        self.ticket.ready.side_effect = lambda: []
        self.ticket.closed.return_value = False
        with mock.patch.object(self.ticket, "backlog", return_value=[]):
            tick.clear_unrated(self.engine, self.CFG)
        self.assertNotIn("r/7", self.rows())

    def test_1270_a_flag_removes_a_label_in_another_case(self):
        tickets = mock.Mock()
        tickets.labels.return_value = ["Size-S"]
        PrepareSource(tickets, {}).set_size("7", "M")
        tickets.untag.assert_called_once_with("7", "Size-S")

    def test_783_the_doctor_ignores_case(self):
        every = [{"name": name} for name in ("Size-S", "size-m", "size-l", "risk-low", "risk-medium", "risk-high")]
        with mock.patch("workshop.doctor.run_json", return_value=every):
            self.assertEqual(rating_labels_made("r", {"path": "/x", "source": "github"}, {}, ())[0].note, "")
