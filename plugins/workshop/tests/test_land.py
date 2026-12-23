"""The tick lands finished runs' drafts: features/land.md."""

import isolation  # noqa: F401
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import CANCELLED, DROPPED, INSTALL_DUE, LANDING, LANDING_HELD, MERGING  # noqa: E402
from workshop import merging  # noqa: E402
from workshop.__main__ import show_status  # noqa: E402
from workshop.features import asks, land  # noqa: E402
from workshop.merging import cancel, finish_merges, merge  # noqa: E402
from workshop.shell import Offline, ToolError  # noqa: E402
from workshop.sources import PrepareSource  # noqa: E402
from workshop.tools import Tools, _checks  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case  # noqa: E402

URL, TOP = "https://github.com/o/r/pull/9", "https://github.com/o/r/pull/10"
TO_DRAFT = [{"event": "convert_to_draft"}]
GREEN, RED, RUNNING = ([{"name": "ci", "state": state, "link": ""}] for state in ("SUCCESS", "FAILURE", "IN_PROGRESS"))


class Lands(Case):
    """A finished S-low run whose draft is green, in a repo that lists S-low and M-medium."""

    def setUp(self):
        super().setUp()
        self.run_ = self.to_verify()
        self.run_.pr, self.run_.cell, self.run_.status, self.run_.pushed, self.run_.opened = URL, "S-low", "done", "a1", False
        self.engine.save(self.run_)
        self.tools.pr = {"isDraft": True, "reviewDecision": "", "baseRefName": "main"}
        self.tools.heads, self.tools.ci_head, self.tools.ci, self.tools.required = ["a1"], "a1", GREEN, ("ci",)
        self.tools.open_threads = lambda url: 0
        self.engine.wait = lambda seconds: None
        self.tools.commit_checks = lambda repo, sha: self.tip
        self.tools.against_base = lambda url, head: {"behind": 0, "base": "b1", "branch": "main", "mergeable": "MERGEABLE", "files": self.files, "theirs": None}
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.tools.merge = lambda url, admin, sha: self.merged.append((url, sha))
        self.tip, self.files, self.merged, self.labels = GREEN, ["a.py"], [], ["size-s", "risk-low"]
        ticket = mock.Mock(**{"labels.side_effect": lambda key: list(self.labels)})
        for patch in (mock.patch("workshop.without_me.prepare_source", side_effect=lambda cfg, name: PrepareSource(ticket, {})), cli_patch("repo_of", return_value=("repo", "9")), mock.patch("workshop.merging.github_repo", return_value="o/r")):
            patch.start()
            self.addCleanup(patch.stop)

    def cfg(self, act=("land", "merge")):
        return {"lead": {"act": list(act)}, "repos": {"repo": {"path": str(self.root), "without_me": {"merge": ["S-low", "M-medium"], "admin": ["S-low", "M-medium"]}}}}

    def tick(self, **how):
        with contextlib.redirect_stdout(io.StringIO()):
            land.tick_ended(self.engine, self.cfg(**how))
        return self.merged

    def change(self, **fields):
        for name, value in fields.items():
            setattr(self.run_, name, value)
        self.engine.save(self.run_)

    def verdict(self, verdict, head="a1"):
        self.engine.store.note("repo", "review-9", "independent_verdict", verdict=verdict, blocking=[], head=head)

    def kinds(self, kind):
        return [e for e in self.engine.store.history() if e["type"] == kind]

    def test_it_merges_at_the_head_it_read_logs_it_and_owes_an_install(self):
        self.assertEqual(self.tick(), [(URL, "a1")])
        self.assertEqual([(e["key"], e["pr"]) for e in self.kinds("landed_by_tick")], [("DE-1", URL)])
        self.assertEqual(self.engine.store.read(INSTALL_DUE), {"due": True})

    def test_no_merge_in_act_makes_no_call_to_github(self):
        self.tools.pr_state = self.tools.checks = mock.Mock(side_effect=AssertionError)
        self.assertEqual(self.tick(act=()), [])
        self.tools.pr_state.assert_not_called()

    def test_no_land_in_act_makes_no_call_to_github(self):
        self.tools.pr_state = self.tools.checks = mock.Mock(side_effect=AssertionError)
        self.assertEqual(self.tick(act=("merge",)), [])
        self.tools.pr_state.assert_not_called()

    def test_doctor_says_whether_landing_is_on(self):
        self.assertEqual(land.doctor(self.cfg(act=("merge",)))[0].note, "off, as `[lead] act` leaves out land")
        self.assertTrue(land.doctor(self.cfg())[0].note.startswith("on:"))

    def other(self, key, **fields):
        run = type(self.run_)(**{**self.run_.__dict__, "key": key, **fields})
        self.engine.save(run)
        return run

    def test_a_push_by_someone_else_waits_for_the_lead_at_low_risk(self):
        self.change(pushed="a0")
        self.assertEqual(self.tick(), [])
        self.verdict("PASS")
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_run_that_is_not_finished_holds_it(self):
        for why, fields in (
            ("at work", {"status": "running", "fixing": True}),
            ("parked", {"status": "parked", "replying": True}),
            ("waiting on you", {"status": "waiting", "replying": True}),
            ("an unsent reply", {"status": "done", "replying": True}),
            ("commits not pushed", {"status": "done", "fixing": True, "replied": True, "left_unpushed": 1}),
            ("a review started again", {"status": "running", "independent": True, "offered": True, "read_head": "a1"}),
        ):
            with self.subTest(why), mock.patch.object(self.engine.store, "all", return_value=[self.run_, self.other("DE-7", **fields)]):
                self.assertEqual((self.tick(), self.tools.notes), ([], []))

    def status(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            show_status(self.engine, self.cfg())
        return [line for line in out.getvalue().splitlines() if line.startswith("unlanded")]

    def test_a_gate_a_stop_or_a_lead_question_that_names_it_holds_it_and_status_says_why(self):
        for kind in ("gate", "stop", "lead"):
            for named in ("DE-1", URL, "#9"):
                with self.subTest(kind=kind, named=named), mock.patch("workshop.features.asks.listing", return_value=[asks.Found("x", kind, f"Is {named}\nsafe to merge?")]):
                    self.assertEqual(self.tick(), [])
                    self.assertEqual(self.status(), [f"unlanded repo/DE-1 an open decision names it: Is {named} safe to merge?"])
        with mock.patch("workshop.features.asks.listing", return_value=[asks.Found("x", "lead", "Is DE-12 or #90 safe?")]):
            self.assertEqual((self.tick(), self.status()), ([(URL, "a1")], []))

    def test_a_drafted_follow_up_that_names_it_holds_nothing(self):
        draft = asks.Found("follow|1", "draft", "File a follow-up ticket: DE-1 leaves a gap?", ref="repo/DE-1")
        with mock.patch("workshop.features.asks.listing", return_value=[draft]):
            self.assertEqual(self.tick(), [(URL, "a1")])

    def test_status_names_an_order_that_holds_it_and_forgets_it_once_merged(self):
        self.change(merge_after="DE-0 ships")
        self.tick()
        self.assertEqual(self.status(), ["unlanded repo/DE-1 it merges only after: DE-0 ships"])
        self.change(merge_after="")
        self.tick()
        self.assertEqual(self.status(), [])

    def test_each_condition_is_checked_again_after_leaving_draft_and_before_the_merge(self):
        def thread():
            self.tools.open_threads = lambda url: 1

        changes = (
            ("main goes red", lambda: setattr(self, "tip", RED)),
            ("main starts CI", lambda: setattr(self, "tip", RUNNING)),
            ("the label turns high", lambda: setattr(self, "labels", ["size-s", "risk-high"])),
            ("changes are requested", lambda: self.tools.pr.update(reviewDecision="CHANGES_REQUESTED")),
            ("a thread opens", thread),
            ("merge-after is set", lambda: self.change(merge_after="DE-0 ships")),
            ("a run starts", lambda: self.other("DE-7", status="running", fixing=True)),
            ("release steps appear", lambda: self.tools.pr.update(body="## Release steps\n\n- Refresh it.\n")),
        )
        for when in ("the wait after leaving draft", "the last read before the merge"):
            for why, change in changes:
                with self.subTest(why=why, when=when):
                    self.setUp()
                    if when.startswith("the wait"):
                        self.engine.wait = lambda seconds, change=change: change()
                    else:
                        self.tools.pr["isDraft"] = False
                        self.engine.store.write("landing.json", {URL: {"head": ""}})
                        self.tools.against_base = self.changing_at_the_last_read(change)
                    self.assertEqual(self.tick(), [])

    def changing_at_the_last_read(self, change):
        read, seen = self.tools.against_base, []

        def against_base(url, head):
            seen.append(url)
            if len(seen) == 3:  # the check before the turn, merge()'s first and merge()'s own read
                change()
            return read(url, head)

        return against_base

    def waits_on_checks(self):
        """A tick that marked the draft ready, which started checks, now green."""
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.tick()
        self.tools.ci, self.now = GREEN, self.now + 200

    def test_one_failed_read_keeps_a_waiting_merge(self):
        self.waits_on_checks()
        self.tools.commit_checks = mock.Mock(side_effect=ToolError("HTTP 502"))
        finish_merges(self.engine, self.cfg())
        self.assertEqual((list(self.engine.store.read(MERGING)), self.tools.notes), ([URL], []))
        self.tools.commit_checks = lambda repo, sha: self.tip
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.merged, [(URL, "a1")])

    def test_a_hold_after_an_update_keeps_the_commit_that_was_reviewed(self):
        self.waits_on_checks()
        self.tools.heads, self.tools.ci_head = ["a2"], "a2"
        self.tools.parents = lambda url, sha: ["a1", "b1"]
        self.engine.store.write(MERGING, {url: entry | {"base": "b1", "ready": False, "checks": ["ci"]} for url, entry in self.engine.store.read(MERGING).items()})
        self.change(merge_after="DE-0 ships")
        finish_merges(self.engine, self.cfg())
        self.assertEqual(list(self.engine.store.read(MERGING)), [URL])
        self.change(merge_after="")
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.merged, [(URL, "a2")])

    def test_a_pr_it_marked_ready_and_now_leaves_is_told_once(self):
        self.engine.wait = lambda seconds: setattr(self, "labels", ["size-s", "risk-high"])
        self.tick()
        self.assertEqual(self.tools.notes, [])
        self.tick()
        self.tick()
        self.assertEqual((len(self.tools.notes), self.merged), (1, []))

    def test_an_open_thread_over_a_red_base_tells_nobody(self):
        self.tools.open_threads, self.tip = (lambda url: 1), RED
        self.tick()
        self.assertEqual(self.tools.notes, [])
        self.tools.open_threads, self.tip = (lambda url: 0), GREEN
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_refused_merge_shows_in_status_until_a_new_head_lands(self):
        real = self.tools.merge
        self.tools.merge = mock.Mock(side_effect=ToolError("GitHub said no"))
        self.tick()
        self.tick()
        self.assertEqual(self.status(), ["unlanded repo/DE-1 its last merge failed at this commit: GitHub said no"])
        self.tools.merge, self.tools.heads, self.tools.ci_head = real, ["a2"], "a2"
        self.change(pushed="a2")
        self.tick()
        self.assertEqual((self.merged, self.status()), ([(URL, "a2")], []))

    def test_the_shared_read_of_a_pr_asks_for_no_author(self):
        with mock.patch("workshop.tools.run_json", return_value={"reviewDecision": "APPROVED"}) as read:
            Tools().pr_state(URL, fresh=True)
        self.assertNotIn("author", read.call_args.args[-1])

    def test_what_the_lead_is_left(self):
        for why, attr, value in (
            ("an unlisted cell", "labels", ["size-l", "risk-low"]),
            ("no size", "labels", ["risk-low"]),
            ("a change to CI", "files", [".github/actions/x.yml"]),
            ("a list of files cut short", "files", None),
        ):
            with self.subTest(why):
                before = getattr(self, attr)
                setattr(self, attr, value)
                self.assertEqual(self.tick(), [])
                setattr(self, attr, before)
        for why, pr in (("Dependabot", {"author": {"login": "app/dependabot"}}), ("release steps", {"body": "## Release steps\n\n- Refresh it.\n"}), ("marked ready by a person", {"isDraft": False})):
            with self.subTest(why), mock.patch.dict(self.tools.pr, pr):
                self.assertEqual(self.tick(), [])
        self.assertEqual(self.tools.notes, [])

    def test_a_wait_is_told_to_nobody_and_tried_again(self):
        for why, change, back in (
            ("a running check", lambda: setattr(self.tools, "ci", RUNNING), lambda: setattr(self.tools, "ci", GREEN)),
            ("a red base", lambda: setattr(self, "tip", RED), lambda: setattr(self, "tip", GREEN)),
            ("a missing check on the base", lambda: setattr(self, "tip", []), lambda: setattr(self, "tip", GREEN)),
            ("a layer below", lambda: self.change(below="DE-0"), lambda: self.change(below="")),
            ("an order", lambda: self.change(merge_after="DE-0 ships"), lambda: self.change(merge_after="")),
            ("a review to come", lambda: self.change(wants_review=True), lambda: self.change(wants_review=False)),
        ):
            with self.subTest(why):
                change()
                self.assertEqual(self.tick(), [])
                back()
        self.tools.merge = mock.Mock(side_effect=Offline("offline"))
        self.tick()
        self.tools.merge = lambda url, admin, sha: self.merged.append((url, sha))
        self.assertEqual(self.tick(), [(URL, "a1")])  # though the go marked it ready
        self.assertEqual(self.tools.notes, [])

    def test_medium_risk_needs_a_review_of_this_commit(self):
        self.labels = ["size-m", "risk-medium"]
        self.change(passed={"ai-review": ["tree", "a0"]})
        self.assertEqual(self.tick(), [])
        self.verdict("PASS")
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_an_ai_review_on_the_head_counts_unless_passed_by_hand(self):
        self.labels = ["size-m", "risk-medium"]
        self.change(passed={"ai-review": ["tree", "a1"]})
        self.engine.store.event(self.run_, "passed", step="ai-review", note="")
        self.assertEqual(self.tick(), [])

    def test_the_latest_verdict_on_the_head_counts_at_any_risk(self):
        self.verdict("PASS")
        self.verdict("CHANGES_NEEDED")
        self.assertEqual(self.tick(), [])

    def test_changes_needed_ends_a_merge_waiting_for_checks(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.tick()
        self.assertTrue(self.engine.store.read(MERGING)[URL]["tick"])
        self.verdict("CHANGES_NEEDED")
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.engine.store.read(MERGING), {})
        self.assertIn("asks for changes", self.engine.store.read(DROPPED)[URL]["why"])
        self.assertEqual(len(self.tools.notes), 1)

    def test_a_waiting_merge_is_yours_once_you_ask_for_it(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.tick()
        self.engine.person = True
        merge(self.engine, self.cfg(), URL)
        self.assertNotIn("tick", self.engine.store.read(MERGING)[URL])

    def test_a_cancel_of_its_own_merge_holds_a_new_head_until_you_go_again(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.tick()
        self.tools.ci, self.tools.ci_head, self.tools.heads = GREEN, "a2", ["a2"]
        cancel(self.engine, self.cfg(), URL)
        self.change(pushed="a2")
        self.assertEqual(self.tick(), [])
        self.assertIn("new go", self.status()[0])
        self.engine.person, self.tools.pr["reviewDecision"] = True, "APPROVED"
        merge(self.engine, self.cfg(), URL)
        self.assertEqual(self.merged, [(URL, "a2")])

    def go_that_waits(self):
        self.tools.pr["reviewDecision"], self.engine.person = "APPROVED", True
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        merge(self.engine, self.cfg(), URL)
        self.engine.person = False

    def test_a_pr_put_back_to_draft_is_left_to_the_lead_for_good(self):
        self.go_that_waits()
        self.tools.pr["isDraft"], self.tools.ci, self.tools.timeline_events = True, GREEN, TO_DRAFT
        finish_merges(self.engine, self.cfg())
        self.tools.heads, self.tools.ci_head, self.tools.notes[:] = ["a2"], "a2", []
        self.change(pushed="a2")
        self.assertEqual((self.tick(), self.tools.pr["isDraft"], self.tools.notes), ([], True, []))
        self.assertEqual(self.status(), ["unlanded repo/DE-1 it was put back to draft"])

    def test_events_it_cannot_read_are_a_wait(self):
        self.tools.timeline_events = ToolError("HTTP 502")
        self.assertEqual((self.tick(), self.tools.pr["isDraft"], self.tools.notes), ([], True, []))
        self.assertIn("HTTP 502", self.status()[0])
        self.tools.timeline_events = []
        self.assertEqual(self.tick(), [(URL, "a1")])

    def test_a_return_to_draft_during_the_wait_after_leaving_draft_stops_it(self):
        self.engine.wait = lambda seconds: setattr(self.tools, "timeline_events", TO_DRAFT)
        self.assertEqual(self.tick(), [])

    def test_the_events_are_read_only_where_all_else_passes(self):
        self.tools.timeline = mock.Mock(return_value=[])
        self.tools.ci = RUNNING
        self.tick()
        self.tools.ci, self.tools.open_threads = GREEN, lambda url: 1
        self.tick()
        self.tools.timeline.assert_not_called()

    def test_your_go_ended_any_other_way_holds_nothing(self):
        self.go_that_waits()
        self.tools.ci = RED
        finish_merges(self.engine, self.cfg())
        self.tools.pr["isDraft"], self.tools.ci, self.tools.heads, self.tools.ci_head = True, GREEN, ["a2"], "a2"
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.change(pushed="a2")
        self.assertEqual((len(self.tools.notes), self.tick()), (1, [(URL, "a2")]))

    def test_your_cancel_keeps_the_tick_off(self):
        self.go_that_waits()
        cancel(self.engine, self.cfg(), URL)
        self.tools.pr["isDraft"], self.tools.ci, self.tools.heads, self.tools.ci_head = True, GREEN, ["a2"], "a2"
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.change(pushed="a2")
        self.assertEqual((self.tick(), self.tools.pr["isDraft"]), ([], True))
        self.engine.person = True
        merge(self.engine, self.cfg(), URL)
        self.assertEqual(self.merged, [(URL, "a2")])

    def test_a_refused_new_go_lifts_nothing(self):
        self.go_that_waits()
        cancel(self.engine, self.cfg(), URL)
        self.tools.pr["isDraft"], self.tools.ci, self.tools.heads, self.tools.ci_head = True, GREEN, ["a2"], "a2"
        self.change(pushed="a2")
        self.engine.person = True
        with self.assertRaises(ToolError):
            merge(self.engine, self.cfg(), URL, "a1" * 4)
        self.engine.person = False
        self.assertEqual(self.tick(), [])

    def test_a_new_go_that_waits_lifts_the_hold(self):
        self.go_that_waits()
        cancel(self.engine, self.cfg(), URL)
        self.tools.pr["isDraft"], self.tools.ci = True, GREEN
        self.go_that_waits()
        self.assertEqual(self.engine.store.read(CANCELLED), {})

    def test_status_drops_old_reasons_while_another_merge_goes_first_or_landing_is_off(self):
        for why, merging, how, said in (("another merge", {TOP: {}}, {}, {URL: "another merge in this repo goes first"}), ("landing off", {}, {"act": ("merge",)}, {})):
            with self.subTest(why):
                self.engine.store.write(LANDING_HELD, {URL: "its checks haven't passed"})
                self.engine.store.write(MERGING, merging)
                self.tick(**how)
                self.assertEqual(self.engine.store.read(LANDING_HELD), said)

    def test_a_cancel_is_said_behind_another_merge(self):
        self.engine.store.write(CANCELLED, {URL: "it waits for a new go"})
        self.engine.store.write(MERGING, {TOP: {}})
        self.tick()
        self.assertEqual(self.engine.store.read(LANDING_HELD), {URL: "it waits for a new go"})

    def test_a_failed_merge_is_told_once_until_the_head_moves(self):
        self.tools.merge = mock.Mock(side_effect=ToolError("GitHub said no"))
        self.tick()
        self.tick()
        self.assertEqual((self.tools.merge.call_count, len(self.tools.notes)), (1, 1))
        self.tools.heads, self.tools.ci_head = ["a2"], "a2"
        self.change(pushed="a2")
        self.tick()  # no longer a draft, and still the tick's to try
        self.assertEqual((self.tools.merge.call_count, len(self.tools.notes)), (2, 2))

    def test_a_waiting_merge_holds_the_next_in_its_repo(self):
        self.engine.store.write(MERGING, {TOP: {}})
        self.assertEqual(self.tick(), [])

    def test_another_repo_goes_ahead_and_owes_no_install(self):
        self.engine.store.write(MERGING, {TOP: {}})
        with cli_patch("repo_of", side_effect=lambda cfg, url: ("other" if url == TOP else "repo", "9")), mock.patch("workshop.merging.github_repo", return_value="o/elsewhere"):
            self.assertEqual(self.tick(), [(URL, "a1")])
        self.assertEqual(self.engine.store.read(INSTALL_DUE), {})

    def test_a_base_that_starts_running_holds_a_waiting_merge(self):
        self.tools.mark_ready = lambda work, url: (self.tools.pr.update(isDraft=False), setattr(self.tools, "ci", RUNNING))
        self.tick()
        self.tools.ci, self.tip, self.now = GREEN, RUNNING, self.now + 200
        finish_merges(self.engine, self.cfg())
        self.assertEqual((self.merged, list(self.engine.store.read(MERGING)), self.tools.notes), ([], [URL], []))
        self.tip = GREEN
        finish_merges(self.engine, self.cfg())
        self.assertEqual(self.merged, [(URL, "a1")])

    def test_an_open_thread_leaves_the_draft_as_it_is(self):
        self.tools.open_threads = lambda url: 1
        self.tick()
        self.assertEqual((self.tools.pr["isDraft"], len(self.tools.notes), self.merged), (True, 1, []))

    def test_a_change_during_the_wait_after_leaving_draft_stops_it(self):
        self.tools.mark_ready = lambda work, url: self.tools.pr.update(isDraft=False)
        self.engine.wait = lambda seconds: self.verdict("CHANGES_NEEDED")
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.tools.notes, [])

    def test_a_stack_lands_whole_from_its_top_or_not_at_all(self):
        self.engine.store.save(type(self.run_)(**{**self.run_.__dict__, "key": "DE-2", "pr": TOP}))
        self.tools.stacked, self.tools.below = True, ()
        self.tools.open_below = lambda url: [{"html_url": URL, "base": {"ref": "main"}}] if url == TOP else []
        self.tools.stack_layers = lambda url: (3, [URL, TOP])
        self.tools.stack_merge = lambda work, number, url: (self.merged.append(number), self.tools.pr.update(state="MERGED"))
        self.tools.pr["isDraft"] = False
        ready = [URL, TOP]
        self.tools.pr_state = lambda url, fresh=False: {"state": "MERGED" if self.merged else "OPEN", "isDraft": url in ready, "baseRefName": "main", "reviewDecision": ""}
        self.tools.mark_ready = lambda work, url: ready.remove(url)
        self.files = [".github/x"]
        self.assertEqual(self.tick(), [])
        self.files = ["a.py"]
        self.tools.timeline = lambda url: TO_DRAFT if url == URL else []
        self.assertEqual((self.tick(), ready), ([], [URL, TOP]))
        self.tools.timeline = lambda url: []
        self.tools.open_threads = lambda url: int(url == TOP)
        self.tick()
        self.tick()
        self.assertEqual((self.merged, ready, len(self.tools.notes)), ([], [URL, TOP], 1))  # one bad layer, told once
        self.tools.open_threads = lambda url: 0
        self.engine.store.write("landing.json", {})
        self.assertEqual(self.tick(), [])  # marked ready, so it waits a tick
        self.assertEqual((self.tick(), ready), ([3], []))
        self.assertEqual({e["pr"] for e in self.kinds("landed_by_tick")}, {URL, TOP})

    def test_a_stack_head_that_moves_after_its_checks_stops_the_merge(self):
        self.engine.store.save(type(self.run_)(**{**self.run_.__dict__, "key": "DE-2", "pr": TOP}))
        self.tools.stacked, self.tools.below = True, ()
        self.tools.pr["isDraft"] = False
        self.engine.store.write("landing.json", {TOP: {"head": ""}})
        self.tools.open_below = lambda url: [{"html_url": URL, "base": {"ref": "main"}}] if url == TOP else []
        self.tools.stack_layers = lambda url: (3, [URL, TOP])
        self.tools.stack_merge = lambda work, number, url: self.merged.append(number)
        self.tools.stack_base = lambda url: "main"
        real, held = merging.hold, []

        def moves_after_the_last_hold(*args, **kwargs):
            found = real(*args, **kwargs)
            held.append(found)
            if len(held) == 4:  # both layers, before marking ready and again before the merge
                self.tools.heads, self.tools.ci_head = ["a2"], "a2"
            return found

        with mock.patch("workshop.merging.hold", moves_after_the_last_hold):
            self.assertEqual(self.tick(), [])
        self.assertEqual(len(self.kinds("merge_refused")), 1)


class StackCalls(unittest.TestCase):
    def test_it_reads_the_open_layers_and_merges_by_the_stacks_number(self):
        layers = {"pull_requests": [{"html_url": "a", "state": "merged"}, {"html_url": URL, "state": "open"}]}
        with mock.patch.object(Tools, "_stack", return_value={"number": 3}), mock.patch("workshop.tools.run_json", return_value=layers):
            self.assertEqual(Tools().stack_layers(URL), (3, [URL]))
        with mock.patch.object(Tools, "_method", return_value="--squash"), mock.patch("workshop.tools.run") as ran:
            Tools().stack_merge(Path("/w"), 3, URL)
        ran.assert_called_once_with("gh", "stack", "merge", "3", "--yes", "--squash", cwd=Path("/w"))


class ListedTwice(unittest.TestCase):
    def test_the_run_that_started_last_counts_for_its_workflow(self):
        def run(state, started, workflow="CI", status="COMPLETED"):
            return {"__typename": "CheckRun", "name": "test", "workflowName": workflow, "conclusion": state, "status": status, "startedAt": started}

        def states(*runs):
            return [c["state"] for c in _checks({"statusCheckRollup": list(runs)})]

        self.assertEqual(states(run("FAILURE", "2026-01-02"), run("SUCCESS", "2026-01-01")), ["FAILURE"])
        self.assertEqual(states(run("SUCCESS", "2026-01-01"), run("", "0001-01-01", status="QUEUED")), ["QUEUED"])
        self.assertEqual(states(run("SUCCESS", "2026-01-01"), run("FAILURE", "2026-01-01", "Docs")), ["SUCCESS", "FAILURE"])
        batched = run("SUCCESS", "2026-01-02") | {"workflowName": None, "checkSuite": {"workflowRun": {"workflow": {"name": "CI"}}}}
        self.assertEqual(states(run("FAILURE", "2026-01-01"), batched), ["SUCCESS"])


if __name__ == "__main__":
    unittest.main()
