"""Acceptance tests: one list of what needs you, one home tab for each run, settling, folded helper runs and the Done lately count."""

import isolation  # noqa: F401
import re
import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from board_acceptance_world import BACKLOG, DELIVERY, HOUR, NOW, OPERATE, REVIEW, TABBED, World, url  # noqa: E402

ENTER = 10


class Everything(World):
    """Runs and PRs of every kind, spread across the four tabs, with two stale asks on merged PRs."""

    def setUp(self):
        super().setUp()
        self.work_item("5")
        self.add("prep-5", stands="working", preparing=True, your_turn=True)
        self.add("101", stands="stop", reason="The tests fail.")
        self.add("102", stands="wait", reason="Pick one.")
        self.add("103", stands="working")
        self.add("104", stands="finished", pr=url(104))
        self.pr(104, mine=True, state="draft")
        self.add("106", stands="finished", pr=url(106), opened=True)
        self.pr(106, mine=True, state="changes requested")
        self.pr(200)
        self.add("pr-201", stands="finished", pr=url(201), reviewing=True, reviewed="abc")
        self.pr(201)
        self.add("reply-300", stands="wait", pr=url(300), replying=True, reason="Check the replies.")
        self.pr(300, mine=True, state="comments to address")
        self.pr(400, move="others", mine=True)
        self.at_release("649", pr=url(649), opened=True, merged_by="ann", deployed="prod")
        self.pr(649, move="done", mine=True, state="merged")
        self.after_merge("110", pr=url(110), opened=True, merged_by="ann")
        self.pr(110, move="done", mine=True, state="merged")
        self.add("sweep-docs", stands="stop", sweeping="docs", reason="The sweep failed.")
        self.add("108", stands="working", pr=url(108), opened=True, merged_by="ann", deployed="preprod")
        self.add("reply-723", stands="wait", pr=url(723), replying=True, reason="Check the replies.")
        self.pr(723, move="done", mine=True, state="merged")
        self.add("727", stands="wait", pr=url(727), opened=True, reason="Pick one.")
        self.pr(727, move="done", mine=True, state="merged")
        self.words = {run.key: run.label for run in self.store.all()}


class OneSource(Everything):
    """Line 1: every view takes what waits on you from one function."""

    WAITING = {"r/prep-5", "r/101", "r/102", url(104), url(106), url(200), url(201), url(300), url(649), url(110), "r/sweep-docs"}

    def test_every_view_lists_the_same_asks(self):
        board = self.look()
        tabs = {name: self.waiting_on(board, tab) for name, tab in TABBED.items()}
        for name, found in tabs.items():
            self.assertEqual(self.count(board, name), len(found), f"the count on {name} and the rows under its Needs you")
        everywhere = [ref for found in tabs.values() for ref in found]
        pile = self.waiting_on(board, NOW)
        self.assertEqual(Counter(self.who(ref) for ref in pile), Counter(self.who(ref) for ref in everywhere), "the Now pile and the rows of all the tabs together")
        self.assertEqual(self.count(board, "Now"), len(pile))
        self.assertEqual({self.who(ref) for ref in pile}, self.WAITING)
        self.assertEqual(len(pile), len(self.WAITING), "each ask once")
        self.assertEqual(self.reminded(), self.WAITING, "the reminders")

    def test_a_question_from_the_lead_counts_on_now_alone_and_what_waits_by_itself_on_no_tab(self):
        card = self.tmp / "card.md"
        card.write_text("Ask: Which table?\nWhy now: Two could hold them.\nOption 1: The old one.\nRecommendation: 1, it is there.\nHolds up: r/1 waits.\n", encoding="utf-8")
        self.assertEqual(self.cli("ask", str(card))[0], 0)
        self.change("101", hold_reason="later")
        self.look()
        self.now += 2 * HOUR
        board = self.look()
        for name, tab in (*TABBED.items(), ("Now", NOW)):
            self.assertEqual(self.count(board, name), len(self.waiting_on(board, tab)), name)
        self.assertEqual(self.count(board, "Now"), len(self.WAITING), "one more, and one held")
        self.assertEqual(sum(self.count(board, name) for name in TABBED), len(self.WAITING) - 1)
        self.assertIn("Principal", self.reminded())

    def test_the_sidebar_says_decide_or_fix_only_for_what_waits(self):
        self.look()
        for run in self.store.all():
            said = self.sidebar(run.key)
            if self.thing(run.key) in self.WAITING:
                self.assertEqual(said.split(" $")[0], self.words[run.key], run.key)
            else:
                self.assertFalse(said.startswith("held"), f"{run.key} reads {said!r}")


class HomeTab(Everything):
    """Line 2: each run has one home tab."""

    HOMES = {
        "Backlog": {"r/prep-5"},
        "Delivery": {"r/101", "r/102", "r/103", url(104)},
        "Review": {url(106), url(200), url(201), url(300), url(400), url(723)},
        "Operate": {url(649), url(110), "r/sweep-docs", url(108)},
    }

    def test_each_run_shows_on_its_home_tab_only(self):
        board = self.look()
        shown = {name: {self.who(ref) for ref in [*self.live_rows(board, tab), *self.done_lately(board, tab)]} for name, tab in TABBED.items()}
        for home, things in self.HOMES.items():
            for thing in things:
                self.assertIn(thing, shown[home], f"{thing} on {home}")
                for name, found in shown.items():
                    if name != home:
                        self.assertNotIn(thing, found, f"{thing} on {name} as well as {home}")


class RealAskAfterMerge(World):
    """Line 3: a real ask after the merge shows once, on Operate and on Now."""

    def setUp(self):
        super().setUp()
        self.at_release("649", pr=url(649), opened=True, merged_by="ann", deployed="prod")
        self.pr(649, move="done", mine=True, state="merged")
        self.after_merge("110", pr=url(110), opened=True, merged_by="ann")
        self.pr(110, move="done", mine=True, state="merged")

    def test_the_release_gate_and_the_after_merge_step_show_once(self):
        board = self.look()
        for thing in (url(649), url(110)):
            self.assertEqual([self.who(ref) for ref in self.waiting_on(board, OPERATE)].count(thing), 1, f"{thing} on Operate")
            self.assertEqual([self.who(ref) for ref in self.waiting_on(board, NOW)].count(thing), 1, f"{thing} on Now")
            self.assertNotIn(thing, [self.who(ref) for ref in self.waiting_on(board, REVIEW)], f"{thing} on Review")
        self.assertEqual((self.count(board, "Operate"), self.count(board, "Review"), self.count(board, "Now")), (2, 0, 2))
        self.assertEqual(set(self.needs_you_json()), {("r", "649"), ("r", "110")})


class StaleWorld(World):
    def setUp(self):
        super().setUp()
        self.add("101", stands="stop", reason="The tests fail.")
        self.add("reply-723", stands="wait", pr=url(723), replying=True, reason="Check the replies.")
        self.pr(723, move="done", mine=True, state="merged")
        self.add("727", stands="wait", pr=url(727), opened=True, reason="Pick one.")
        self.pr(727, move="done", mine=True, state="merged")

    def assert_settled(self, board):
        for name, tab in (*TABBED.items(), ("Now", NOW)):
            asks = {self.who(ref) for ref in self.waiting_on(board, tab)}
            self.assertFalse(asks & {url(723), url(727)}, f"a stale ask under Needs you on {name}")
        self.assertEqual({name: self.count(board, name) for name in ("Now", "Backlog", "Delivery", "Review", "Operate")}, {"Now": 1, "Backlog": 0, "Delivery": 1, "Review": 0, "Operate": 0})
        self.assertFalse(self.reminded() & {url(723), url(727)}, "a stale ask in a reminder")
        for key in ("reply-723", "727"):
            self.assertFalse(self.sidebar(key).startswith("held"), f"{key} reads {self.sidebar(key)!r}")
        self.assertEqual(set(self.needs_you_json()), {("r", "101")})


class StaleAsk(StaleWorld):
    """Line 4: a stale ask on a merged PR settles."""

    def test_a_reply_and_a_delivery_left_waiting_on_a_merged_pr_settle(self):
        board = self.look()
        self.assert_settled(board)
        self.assertIn(url(723), {self.who(ref) for ref in self.done_lately(board, REVIEW)}, "reply-723 in Done lately on Review")
        lately = {self.who(ref) for tab in (REVIEW, OPERATE) for ref in self.done_lately(board, tab)}
        self.assertIn(url(727), lately, "727 in Done lately on its home tab")


class SettleKept(StaleWorld):
    """Line 5: workshop keeps a settle once it has seen one."""

    def test_a_settle_outlasts_the_pr_leaving_the_snapshot(self):
        self.look()
        self.drop_pr(723)
        self.drop_pr(727)
        board = self.look()
        self.assert_settled(board)


class SettleByTime(World):
    """Line 6: a done run with no open PR settles once done_hours pass with no new event, and nothing that waits on a person settles by time."""

    def test_a_quiet_done_run_settles(self):
        self.add("120", stands="finished", quiet=30)
        self.add("121", stands="finished", quiet=2)
        board = self.look()
        for name, tab in TABBED.items():
            self.assertNotIn(("r", "120"), self.live_rows(board, tab), f"in a live list on {name}")
        self.assertIn(("r", "120"), self.done_lately(board, DELIVERY))
        self.assertIn(("r", "121"), self.live_rows(board, DELIVERY), "a day hasn't passed")
        self.assertIn("120", [run["key"] for run in self.status_json()["runs"]])

    def test_a_draft_at_your_your_review_stays(self):
        self.add("130", stands="finished", pr=url(130), quiet=30)
        self.pr(130, mine=True, state="draft", quiet=30)
        board = self.look()
        self.assertIn(url(130), {self.who(ref) for ref in self.waiting_on(board, DELIVERY)})

    def test_a_run_at_preprod_stays(self):
        self.add("131", stands="finished", pr=url(131), opened=True, merged_by="ann", deployed="preprod", quiet=30)
        self.pr(131, move="done", mine=True, state="merged", quiet=30)
        self.assert_live(url(131), OPERATE)

    def test_a_run_on_data_with_people_stays(self):
        self.at_release("132", pr=url(132), opened=True, merged_by="ann", deployed="prod", on_data=True, quiet=30)
        self.pr(132, move="done", mine=True, state="merged", quiet=30)
        self.assert_live(url(132), OPERATE)

    def test_an_open_pr_with_reviewers_stays(self):
        self.add("133", stands="finished", pr=url(133), opened=True, quiet=30)
        self.pr(133, move="others", mine=True, quiet=30, waiting_on=["ann"])
        self.assert_live(url(133), REVIEW)

    def assert_live(self, thing, tab):
        board = self.look()
        self.assertIn(thing, {self.who(ref) for ref in self.live_rows(board, tab)})
        self.assertNotIn(thing, {self.who(ref) for ref in self.done_lately(board, tab)})


class DoneLatelyWindow(World):
    """Line 7: Done lately keeps a settled run for done_hours from the time it settled, 72 hours on Operate."""

    def test_delivery_keeps_it_a_day_from_the_settle(self):
        self.add("120", stands="finished", quiet=30)
        self.look()
        self.now += 17 * 3600
        self.assertIn(("r", "120"), self.done_lately(self.look(), DELIVERY))
        self.now += 8 * 3600
        board = self.look()
        self.assertNotIn(("r", "120"), self.done_lately(board, DELIVERY))
        self.assertNotIn(("r", "120"), self.live_rows(board, DELIVERY))
        self.assertIn("120", [run["key"] for run in self.status_json()["runs"]])

    def test_operate_keeps_it_three_days_from_the_settle(self):
        """The plan leaves open how long a run on Operate stays quiet before it settles, so the clock moves an hour at a time until it does."""
        self.add("sweep-logs", stands="finished", sweeping="logs", quiet=20)
        for _ in range(80):
            if ("r", "sweep-logs") in self.done_lately(self.look(), OPERATE):
                break
            self.now += 3600
        else:
            self.fail("sweep-logs never reached Done lately on Operate")
        self.now += 70 * 3600
        self.assertIn(("r", "sweep-logs"), self.done_lately(self.look(), OPERATE), "70 hours after it settled")
        self.now += 3 * 3600
        board = self.look()
        self.assertNotIn(("r", "sweep-logs"), self.done_lately(board, OPERATE), "73 hours after it settled")
        self.assertNotIn(("r", "sweep-logs"), self.live_rows(board, OPERATE))


class Fold(World):
    """Line 12: helper runs fold under their work item as one row that names the helper."""

    def test_helpers_on_a_delivery_pr_join_its_row(self):
        self.add("9", stands="finished", pr=url(140), opened=True)
        self.pr(140, mine=True, state="changes requested")
        self.add("reply-140", stands="wait", replying=True, pr=url(140), reason="Check the replies.")
        self.add("ci-140", stands="working", fixing=True, pr=url(140))
        self.add("conflict-140", stands="finished", fixing=True, resolving=True, replied=True, pr=url(140))
        self.add("rev-140", stands="working", independent=True, reviewing=True, pr=url(140))
        board = self.look()
        for width in (120, 80):
            lines = self.listing(board, REVIEW, width)
            found = [line for line in lines if line.ref and self.who(line.ref) == url(140)]
            self.assertEqual(len(found), 1, f"rows for the delivery at {width} columns")
            self.assertRegex(found[0].text, r"\bheld\b")
            self.assertIn("reply", found[0].text, f"the helper named at {width} columns")
        for name, tab in (("Delivery", DELIVERY), ("Operate", OPERATE), ("Backlog", BACKLOG)):
            self.assertNotIn(url(140), {self.who(ref) for ref in [*self.live_rows(board, tab), *self.done_lately(board, tab)]}, name)
        self.assertEqual([self.who(ref) for ref in self.waiting_on(board, NOW)].count(url(140)), 1)

    def test_operate_never_lists_a_helper_beside_its_work_item(self):
        self.at_release("15", pr=url(151), opened=True, merged_by="ann", deployed="prod")
        self.pr(151, move="done", mine=True, state="merged")
        self.add("reply-151", stands="finished", replying=True, replied=True, landed="merged", pr=url(151), quiet=1)
        board = self.look()
        shown = [*self.live_rows(board, OPERATE), *self.done_lately(board, OPERATE)]
        self.assertEqual([self.who(ref) for ref in shown].count(url(151)), 1)
        self.assertNotIn(("r", "reply-151"), shown)


class NoDelivery(World):
    """Line 13: a run on a PR with no delivery shows as it does today."""

    def test_a_review_and_a_reply_keep_their_own_rows(self):
        self.add("pr-201", stands="finished", pr=url(201), reviewing=True, reviewed="abc")
        self.pr(201)
        self.add("reply-300", stands="wait", pr=url(300), replying=True, reason="Check the replies.")
        self.pr(300, mine=True, state="comments to address")
        board = self.look()
        rows = [line for line in self.listing(board, REVIEW) if line.ref]
        for thing, word in ((url(201), "check"), (url(300), "held")):
            found = [line for line in rows if self.who(line.ref) == thing]
            self.assertEqual(len(found), 1, thing)
            self.assertRegex(found[0].text, rf"\b{word}\b")
        self.assertEqual({self.who(ref) for ref in self.waiting_on(board, REVIEW)}, {url(201), url(300)})


class DoneLatelyCount(World):
    """Line 14: Done lately is one line with a count, and s opens the list under it."""

    def setUp(self):
        super().setUp()
        self.add("160", stands="stop", landed="dropped", quiet=1)
        self.pr(170, move="done", mine=True, state="merged", quiet=1)
        self.pr(171, move="done", mine=True, state="merged", quiet=2)
        self.add("180", stands="finished", landed="merged", deployed="prod", merged_by="ann", pr=url(180), opened=True, quiet=1)

    def test_each_tab_shows_a_count_that_s_opens(self):
        board = self.look()
        for tab, ref in ((DELIVERY, ("r", "160")), (REVIEW, ("#pr", url(170))), (OPERATE, ("r", "180"))):
            lines = self.listing(board, tab)
            heads = [line for line in lines if re.match(r"^[\W]*Done lately \d+", line.text.strip())]
            self.assertEqual(len(heads), 1, f"one Done lately line on tab {tab}")
            count = int(re.search(r"Done lately (\d+)", heads[0].text)[1])
            self.assertEqual(self.section(lines, "Done lately"), [], "no rows while it's shut")
            board.press(ord("s"), 120)
            opened = self.section(self.listing(board, tab), "Done lately")
            self.assertEqual(len(opened), count)
            self.assertIn(self.who(ref), {self.who(line.ref) for line in opened if line.ref})
            board.press(ord("s"), 120)
            self.assertEqual(self.section(self.listing(board, tab), "Done lately"), [], "s shuts it again")

    def test_a_filter_finds_rows_behind_the_count(self):
        board = self.look()
        for tab, typed, thing in ((DELIVERY, "160", "r/160"), (REVIEW, "Change 170", url(170)), (OPERATE, "180", url(180))):
            self.listing(board, tab)
            board.press(ord("/"), 120)
            for char in typed:
                board.press(ord(char), 120)
            board.press(ENTER, 120)
            found = {self.who(ref) for ref in self.rows(self.listing(board, tab))}
            self.assertIn(thing, found, f"/{typed} on tab {tab}")
            board.filter = ""


if __name__ == "__main__":
    unittest.main()
