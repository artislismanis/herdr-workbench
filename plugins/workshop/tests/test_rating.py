"""Every ticket has one size and one risk label before work starts on it."""

import isolation  # noqa: F401
import contextlib
import io
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workshop import __main__ as cli  # noqa: E402
from workshop.boardview import Standing  # noqa: E402
from workshop.doctor import rating_labels_made  # noqa: E402
from workshop.engine import Park  # noqa: E402
from workshop.launch import LockLost, begin, begin_prepare, carry_rating, rate  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import Item, MarkdownSource, MultiSource, PrepareSource, SweepSource, rating_labels  # noqa: E402
from workshop.stats import stats, stats_data  # noqa: E402
from workshop.store import UNRATED, Run, Store  # noqa: E402
from workshop.tick import clear_unrated, start_ready  # noqa: E402
from workshop.tools import UsageLimit  # noqa: E402
from cli_patch import cli_patch, cli_patch_multiple  # noqa: E402
from fakes import rates  # noqa: E402


class Rating(unittest.TestCase):
    """A real log and state, with the ticket, the model and the engine faked."""

    CFG = {"repos": {"r": {"path": "/x"}}}

    def setUp(self):
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.calls, self.held = [], []
        self.engine = mock.Mock()
        self.engine.store = Store(Path(tmp.name))
        self.engine.clock.return_value = 1000.0
        self.engine.tools.claude.side_effect = lambda *args, **how: (self.calls.append(f"read {how['tags']['step']}"), rates(*args, **how))[1]
        self.engine.start.side_effect = self.start
        self.ticket = mock.Mock(label="ai")
        self.ticket.labels.side_effect = lambda key: list(self.held)
        self.ticket.tag.side_effect = lambda key, label: (self.calls.append(f"label {label}"), self.held.append(label))
        self.ticket.guard.return_value = ""
        self.ticket.closed.return_value = False
        self.ticket.body.return_value = "Body"
        self.ticket.backlog.side_effect = lambda: [] if self.ticket.closed.return_value else [Item("7", "T", list(self.held), True, "")]
        patch = cli_patch("make_source", return_value=self.ticket)
        patch.start()
        self.addCleanup(patch.stop)

    def start(self, name, key, *args, **how):
        self.calls.append("claim")
        return Run(name, key, "/x", "main", {"name": "ticket", "steps": []})

    def begin(self, **how):
        return begin(self.engine, self.CFG, "r", "7", **how)

    def events(self, kind):
        return [e for e in self.engine.store.history() if e["type"] == kind]

    def unrated(self):
        return self.engine.store.read(UNRATED)

    def test_an_unlabelled_ticket_is_read_labelled_and_then_claimed(self):
        self.begin()
        self.assertEqual(self.calls, ["read size", "read risk", "label size-l", "label risk-low", "claim"])
        [profiled] = self.events("profiled")
        self.assertEqual((profiled["size"], profiled["sized_by"], profiled["risk"], profiled["rated_by"]), ("L", "ai", "low", "ai"))
        self.assertFalse(self.engine.store.judged("r", "7"))

    def test_only_the_missing_label_is_read(self):
        self.held = ["size-s"]
        self.begin()
        self.assertEqual(self.calls, ["read risk", "label risk-low", "claim"])

    def test_a_lost_lock_stops_a_tick_on_a_repo_with_several_sources(self):
        source = mock.Mock(spec=MultiSource)
        source.failed, source.held.return_value, source.ready.return_value = {}, [], ["gh:7", "gh:8"]
        source.guard.return_value = ""
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        lost = mock.Mock(side_effect=LockLost("busy"))
        with cli_patch("make_source", return_value=source), cli_patch_multiple(save_skipped=mock.Mock(), running=mock.Mock(return_value=[])), mock.patch("workshop.tick.ticket_pipeline"), mock.patch("workshop.tick.rate", lost), self.assertRaises(LockLost):
            start_ready(self.engine, self.CFG | {"max_active": 9})
        self.assertEqual((lost.call_count, self.calls), (1, []))

    def test_prepare_stops_where_the_ticket_started_during_the_read(self):
        def read(*args, **how):
            self.engine.store.save(Run("r", "7", "/x", "main", {"name": "ticket", "steps": []}))
            return rates(*args, **how)

        self.engine.tools.claude.side_effect = read
        with self.assertRaisesRegex(KeyError, "already in delivery"):
            begin_prepare(self.engine, self.CFG, "r/7")
        self.ticket.move.assert_not_called()

    def test_labels_set_by_hand_are_left_alone(self):
        self.held = ["size-s", "risk-high"]
        self.begin()
        self.assertEqual(self.calls, ["claim"])
        self.ticket.untag.assert_not_called()

    def test_a_label_changed_after_a_read_is_the_one_used(self):
        self.begin()
        self.held = ["size-m", "risk-low"]
        self.begin()
        last = self.events("profiled")[-1]
        self.assertEqual((last["size"], last["sized_by"], last["rated_by"]), ("M", "label", "ai"))

    def test_a_label_added_while_the_model_reads_stays(self):
        def read(*args, **how):
            self.held = ["size-s", "risk-high"]
            return rates(*args, **how)

        self.engine.tools.claude.side_effect = read
        self.begin()
        self.assertEqual((self.held, self.events("sized")), (["size-s", "risk-high"], []))
        self.assertEqual(self.events("profiled")[0]["sized_by"], "label")

    def test_a_second_label_added_during_the_read_stops_it(self):
        def read(*args, **how):
            self.held = ["size-s", "size-m"]
            return rates(*args, **how)

        self.engine.tools.claude.side_effect = read
        with self.assertRaisesRegex(Park, "two size labels"):
            self.begin()
        self.engine.start.assert_not_called()

    def test_a_failed_read_starts_and_writes_nothing_even_with_override(self):
        for override in (False, True):
            for reply in ({"result": "Small, I think"}, ToolError("claude failed")):
                with self.subTest(override=override, reply=reply):
                    answer = reply if isinstance(reply, Exception) else {**rates("", "", [], tags={"step": "size"}), **reply}
                    self.engine.tools.claude.side_effect = [answer, answer]
                    with self.assertRaisesRegex(Park, "7 has no size or risk"):
                        self.begin(override=override)
                    self.assertEqual((self.held, self.events("sized"), self.events("profiled")), ([], [], []))
                    self.engine.start.assert_not_called()
                    self.assertIn("r/7", self.unrated())

    def test_two_labels_of_a_kind_stop_it_with_no_read(self):
        self.held = ["size-s", "size-m"]
        with self.assertRaisesRegex(Park, "two size labels, S and M"):
            self.begin()
        self.assertEqual((self.calls, self.held), ([], ["size-s", "size-m"]))

    def test_a_start_that_would_be_refused_costs_no_read(self):
        self.engine.refuse.side_effect = Park("7 already has a run.")
        with self.assertRaises(Park):
            self.begin()
        self.assertEqual(self.calls, [])

    def test_the_tick_waits_an_hour_and_you_do_not(self):
        self.engine.tools.claude.side_effect = ToolError("claude failed")
        for now, patient, read in ((1000, True, 1), (4599, True, 1), (4599, False, 2), (8200, True, 3)):
            self.engine.clock.return_value = now
            with self.assertRaises(Park):
                rate(self.engine, self.CFG, "r", "7", patient=patient)
            self.assertEqual(self.engine.tools.claude.call_count, read, (now, patient))

    def test_a_usage_limit_waits_for_the_reset(self):
        self.engine.tools.claude.side_effect = UsageLimit("limit", 90000.0)
        with self.assertRaises(Park):
            self.begin()
        self.assertEqual(self.unrated()["r/7"]["retry_at"], 90000.0)

    def test_the_tick_reads_labels_and_starts_a_queued_ticket(self):
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        self.ticket.ready.return_value, self.ticket.held.return_value = ["7"], []
        with cli_patch("running", return_value=[]), cli_patch("save_skipped"), contextlib.redirect_stdout(io.StringIO()):
            cli.start_ready(self.engine, self.CFG | {"max_active": 2})
        self.assertEqual(self.calls, ["read size", "read risk", "label size-l", "label risk-low", "claim"])

    def test_the_tick_starts_nothing_where_the_read_fails_and_says_why_once(self):
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        self.ticket.ready.return_value, self.ticket.held.return_value = ["7"], []
        self.engine.tools.claude.side_effect = ToolError("claude failed")
        out = io.StringIO()
        with cli_patch("running", return_value=[]), cli_patch("save_skipped"), contextlib.redirect_stdout(out):
            cli.start_ready(self.engine, self.CFG | {"max_active": 2})
            cli.start_ready(self.engine, self.CFG | {"max_active": 2})
        self.engine.start.assert_not_called()
        self.assertEqual((out.getvalue().count("didn't start"), self.engine.tools.claude.call_count), (1, 1))

    def test_a_slot_filled_during_the_read_starts_no_other_ticket(self):
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        self.ticket.ready.return_value, self.ticket.held.return_value = ["7", "8"], []
        active = []
        self.ticket.labels.side_effect = lambda key: ["size-s", "risk-low"] if key == "8" else list(self.held)
        self.engine.tools.claude.side_effect = lambda *args, **how: (active.extend(["x", "y"]), rates(*args, **how))[1]
        with cli_patch("running", side_effect=lambda _: active), cli_patch("save_skipped"), contextlib.redirect_stdout(io.StringIO()):
            cli.start_ready(self.engine, self.CFG | {"max_active": 2})
        self.engine.start.assert_not_called()

    def test_prepare_reads_and_labels_before_its_talk(self):
        self.engine.start.side_effect = lambda *args, **how: self.calls.append("talk")
        with contextlib.redirect_stdout(io.StringIO()):
            cli.begin_prepare(self.engine, self.CFG, "r/7")
        self.assertEqual(self.calls, ["read size", "read risk", "label size-l", "label risk-low", "talk"])

    def test_a_failed_read_drops_the_reads_saved_before_it(self):
        self.engine.tools.claude.side_effect = ToolError("the model is down")
        with self.assertRaises(Park):
            self.begin()
        self.engine.tools.cool.assert_called_once_with()

    def test_a_clash_found_after_a_read_sees_the_slot_filled_during_it(self):
        def read(*args, **how):
            self.held += ["size-s", "size-l"]
            self.engine.store.save(Run("r", "9", "/x", "main", {"name": "ticket", "steps": []}))
            return rates(*args, **how)

        self.engine.tools.claude.side_effect = read
        self.ticket.labels.side_effect = lambda key: list(self.held) if key.removeprefix("prep-") == "7" else ["size-s", "risk-low"]
        self.ticket.ready.return_value = ["7", "8"]
        self.ticket.held.return_value = []
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        cfg = {"repos": {"r": {"path": "/x"}}, "max_active": 1}
        with cli_patch_multiple(save_skipped=mock.Mock()), mock.patch("workshop.tick.ticket_pipeline"), contextlib.redirect_stdout(io.StringIO()):
            start_ready(self.engine, cfg)
        self.engine.start.assert_not_called()

    def test_prepare_with_a_failed_read_neither_talks_nor_queues(self):
        self.engine.tools.claude.side_effect = ToolError("claude failed")
        with self.assertRaises(Park):
            cli.begin_prepare(self.engine, self.CFG, "r/7")
        self.assertEqual(self.held, [])
        self.engine.start.assert_not_called()
        self.ticket.move.assert_not_called()

    def test_needs_you_lists_it_until_it_has_both_labels_or_closes(self):
        self.held = ["risk-low", "risk-high"]
        with self.assertRaises(Park):
            self.begin()
        engine = mock.Mock(store=self.engine.store, reviewable=lambda run: False)
        for as_json in (False, True):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli.show_needs_you(engine, self.CFG, as_json)
            self.assertIn("two risk labels", json.loads(out.getvalue())["unrated"][0]["why"] if as_json else out.getvalue())
        [row] = Standing.of(self.engine.store, lambda run: False, time.time()).asks()
        self.assertEqual((row.ref, row.tab), (("#ticket", "r/7"), "Delivery"))
        self.assertEqual([w.name for w in Standing.of(self.engine.store, lambda run: False, time.time()).waiting()], ["r/7"])
        clear_unrated(self.engine, self.CFG)
        self.assertIn("r/7", self.unrated())
        for held, closed in ((["size-s", "risk-low"], False), ([], True)):
            self.engine.store.write(UNRATED, {"r/7": {"why": "x", "since": "2026-12-22T10:00:00Z", "retry_at": 0}})
            self.held, self.ticket.closed.return_value = held, closed
            clear_unrated(self.engine, self.CFG)
            self.assertEqual(self.unrated(), {})

    def test_the_row_goes_when_an_intent_file_is_closed(self):
        folder = self.engine.store.root / "intents"
        (folder / "closed").mkdir(parents=True)
        (folder / "closed" / "a.md").write_text("# A\n")
        self.engine.store.write(UNRATED, {"r/a": {"why": "x", "since": "2026-12-22T10:00:00Z", "retry_at": 0}})
        with cli_patch("make_source", return_value=MarkdownSource(folder)):
            clear_unrated(self.engine, self.CFG)
        self.assertEqual(self.unrated(), {})

    def test_a_run_on_a_pr_carries_its_deliverys_rating(self):
        delivery = Run("r", "7", "/x", "main", {"steps": []}, pr="u")
        fix = Run("r", "ci-3", "/x", "main", {"steps": []}, pr="u", fixing=True)
        self.engine.store.save(delivery)
        self.engine.store.event(delivery, "profiled", cell="S-low", size="S", sized_by="ai", risk="low", rated_by="label", decided="workshop", floor="")
        carry_rating(self.engine, fix)
        carry_rating(self.engine, Run("r", "ci-9", "/x", "main", {"steps": []}, pr="other", fixing=True))
        self.assertEqual([(e["key"], e["cell"], e["size"], e["sized_by"], e["risk"], e["rated_by"]) for e in self.events("profiled")[1:]], [("ci-3", "", "S", "ai", "low", "label")])


class Outage(unittest.TestCase):
    """Twenty queued tickets have no labels and the last has both, while the model is down."""

    CFG = Rating.CFG | {"max_active": 99}
    setUp = Rating.setUp
    start = Rating.start
    unrated = Rating.unrated

    def queue(self):
        self.labels = {str(n): [] for n in range(20)} | {"20": ["size-s", "risk-low"]}
        self.engine.in_order.side_effect = lambda repo, keys: keys
        self.engine.throttle.hold_new.return_value = ""
        self.engine.tools.claude.side_effect = ToolError("the model is down")
        self.ticket.ready.side_effect = lambda: list(self.labels)
        self.ticket.held.return_value = []
        self.ticket.labels.side_effect = lambda key: list(self.labels[key.removeprefix("prep-")])
        self.ticket.backlog.side_effect = lambda: [Item(key, "T", list(found), True, "") for key, found in self.labels.items()]

    def tick(self, now):
        self.engine.clock.return_value = now
        for made in (self.engine.tools.claude, self.engine.start, self.ticket.labels, self.ticket.guard, self.ticket.backlog):
            made.reset_mock()
        with cli_patch("running", return_value=[]), cli_patch("save_skipped"), mock.patch("workshop.tick.ticket_pipeline"), contextlib.redirect_stdout(io.StringIO()):
            clear_unrated(self.engine, self.CFG)
            start_ready(self.engine, self.CFG)
        return self.engine.tools.claude.call_count, [made.args[1] for made in self.engine.start.call_args_list]

    def test_one_failed_read_stops_the_reads_and_a_waiting_ticket_costs_no_call(self):
        self.queue()
        self.assertEqual(self.tick(1000), (1, ["20"]))
        self.assertEqual(list(self.unrated()), ["r/0"])
        self.assertEqual(self.tick(1100)[0], 0)
        asked = [made.args[0] for made in (*self.ticket.labels.call_args_list, *self.ticket.guard.call_args_list)]
        self.assertEqual({key.removeprefix("prep-") for key in asked}, {"20"})
        self.assertEqual(self.ticket.backlog.call_count, 2)  # one to clear rows and one for the queue
        self.assertEqual(self.tick(1600)[0], 1)
        self.assertEqual(list(self.unrated()), ["r/0", "r/1"])

    def test_a_ticket_rated_at_prepare_needs_no_read_and_is_not_paused(self):
        self.queue()
        self.engine.store.note("r", "prep-1", "sized", size="S", by="you", suggested="")
        self.engine.store.note("r", "prep-1", "rated", risk="low", by="you", suggested="")
        self.assertEqual(self.tick(1000), (1, ["1", "20"]))

    def test_a_waiting_ticket_labelled_by_hand_starts_on_the_next_tick(self):
        self.queue()
        self.tick(1000)
        self.labels["0"] = ["size-s", "risk-low"]
        self.assertIn("0", self.tick(1100)[1])

    def test_a_label_set_by_hand_just_before_the_write_is_not_removed(self):
        reads, answered = [], []

        def answer(*args, **how):
            answered.append(how)
            return rates(*args, **how)

        def labels(key):
            found = list(self.held)
            if answered:
                reads.append(key)
            if len(reads) == 2 and "size-s" not in self.held:  # after the last check, and before the write
                self.held.append("size-s")
            return found

        self.engine.tools.claude.side_effect = answer
        self.ticket.labels.side_effect = labels
        rate(self.engine, self.CFG, "r", "7")
        self.ticket.untag.assert_not_called()
        self.assertIn("size-s", self.held)

    def test_a_label_in_another_case_is_seen(self):
        self.held = ["Size-S", "RISK-LOW"]
        begin(self.engine, self.CFG, "r", "7")
        self.assertEqual(self.calls, ["claim"])

    def test_a_ticket_taken_out_of_the_queue_loses_its_row(self):
        self.queue()
        self.tick(1000)
        del self.labels["0"]
        self.ticket.backlog.side_effect = lambda: [Item("0", "T", [], False, "")]
        self.tick(1100)
        self.assertNotIn("r/0", self.unrated())

    def test_a_row_from_a_start_by_hand_on_an_unqueued_ticket_stays(self):
        self.engine.tools.claude.side_effect = ToolError("the model is down")
        with self.assertRaises(Park):
            begin(self.engine, self.CFG, "r", "7")
        self.ticket.backlog.side_effect = lambda: [Item("7", "T", [], False, "")]
        clear_unrated(self.engine, self.CFG)
        self.assertIn("r/7", self.unrated())


class Filing(unittest.TestCase):
    def rate(self, kind, ticket):
        return {"size": "S", "risk": "high"}[kind]

    def test_named_labels_and_a_size_are_used_and_only_the_rest_is_read(self):
        asked = []
        rate = lambda kind, ticket: asked.append(kind) or self.rate(kind, ticket)
        self.assertEqual(rating_labels({}, "T", "B", rate, ["x", "risk-low"], "m"), ["x", "risk-low", "size-m"])
        self.assertEqual(asked, [])
        self.assertEqual(rating_labels({"small": "XS"}, "T", "B", rate, size="X-Small (1 Day)"), ["XS", "risk-high"])

    def test_a_follow_up_is_filed_with_both_labels(self):
        tickets = mock.Mock()
        PrepareSource(tickets, {}).hand_on_new("7", "", "T", "B", rate=self.rate)
        self.assertEqual(tickets.hand_on_new.call_args.kwargs["labels"], ["size-s", "risk-high"])

    def test_a_github_follow_up_keeps_the_size_it_asks_for_and_drops_the_origins(self):
        from workshop.sources import GitHubSource

        made = []
        with mock.patch("workshop.sources.run", side_effect=lambda *a, **k: made.append(a) or "u/12"), mock.patch("workshop.sources.run_json", return_value={"labels": [{"name": "size-l"}, {"name": "bug"}]}):
            PrepareSource(GitHubSource(Path("/x"), "ai"), {}).hand_on_new("7", "", "T", "B", rate=self.rate, labels=["size-m"])
        [create] = [a for a in made if a[1:3] == ("issue", "create")]
        self.assertEqual([create[i + 1] for i, a in enumerate(create) if a == "--label"], ["bug", "size-m", "risk-high"])

    def test_a_github_follow_up_cannot_ask_for_a_stage(self):
        from workshop.sources import GitHubSource

        made = []
        with mock.patch("workshop.sources.run", side_effect=lambda *a, **k: made.append(a) or "u/12"), mock.patch("workshop.sources.run_json", return_value={"labels": []}):
            PrepareSource(GitHubSource(Path("/x"), "ai"), {}).hand_on_new("7", "", "T", "B", labels=["planned", "extra"])
        [create] = [a for a in made if a[1:3] == ("issue", "create")]
        self.assertEqual([create[i + 1] for i, a in enumerate(create) if a == "--label"], ["extra"])

    def test_a_failed_read_files_nothing(self):
        tickets = mock.Mock()

        def fails(kind, ticket):
            raise ToolError("claude failed")

        with self.assertRaisesRegex(ToolError, "claude failed"):
            PrepareSource(tickets, {}).hand_on_new("7", "", "T", "B", rate=fails)
        with self.assertRaises(ToolError):
            SweepSource(tickets, "deps", []).create("T", "B", rate=fails)
        tickets.hand_on_new.assert_not_called()
        tickets.create.assert_not_called()

    def test_a_sweeps_ticket_is_filed_with_both_labels_under_your_names(self):
        tickets = mock.Mock()
        SweepSource(tickets, "deps", [], names={"high_risk": "sev1"}).create("T", "B", rate=self.rate)
        self.assertEqual(tickets.create.call_args.kwargs["labels"], ["size-s", "sev1"])


class Doctor(unittest.TestCase):
    def test_it_warns_and_passes_where_a_label_is_missing(self):
        repo = {"path": "/x", "source": "github"}
        every = [{"name": f"{kind}"} for kind in ("size-s", "size-m", "size-l", "risk-low", "risk-medium", "risk-high")]
        with mock.patch("workshop.doctor.run_json", return_value=every[:-1]):
            [found] = rating_labels_made("r", repo, {}, ())
        self.assertEqual((found.ok, "risk-high" in found.note, "size-s" in found.note), (True, True, False))
        with mock.patch("workshop.doctor.run_json", return_value=every):
            self.assertEqual(rating_labels_made("r", repo, {}, ())[0].note, "")
        self.assertEqual(rating_labels_made("r", {"path": "/x", "source": "jira"}, {}, ()), [])


class Stats(unittest.TestCase):
    def test_a_ticket_that_only_had_reads_is_no_prepare_by_size(self):
        spent = {"type": "spent", "repo": "r", "key": "prep-7", "step": "risk", "usd": 0.01, "minutes": 0.1, "tokens_in": 1, "tokens_out": 1}
        sized = {"type": "sized", "repo": "r", "key": "prep-7", "size": "M", "by": "ai"}
        for events in ([spent], [sized, spent]):
            self.assertNotIn("Prepare cost by size", stats(events))

    def test_finished_tickets_are_tabled_by_size_and_risk_with_their_pr_runs(self):
        spent = lambda key, usd: {"type": "spent", "repo": "r", "key": key, "step": "implement", "usd": usd, "minutes": 2.0, "tokens_in": 1, "tokens_out": 1}
        done = lambda key, pr: {"type": "finished", "repo": "r", "key": key, "pr": pr, "at": "2026-12-22T10:00:00Z"}
        rated = {"type": "profiled", "repo": "r", "key": "7", "size": "S", "risk": "high"}
        events = [rated, spent("7", 1.0), done("7", "u/pull/3"), spent("ci-3", 0.5), done("ci-3", "u/pull/3"), spent("8", 2.0), done("8", "u/pull/4")]
        found = stats_data(events)
        self.assertEqual(found["by_size"]["S"], {"tickets": 1, "cost_per_ticket": 1.5, "minutes_per_ticket": 4.0, "first_pass": 1, "unpriced": False})
        self.assertEqual((list(found["by_size"]), list(found["by_risk"])), (["S", "unrated"], ["high", "unrated"]))


if __name__ == "__main__":
    unittest.main()
