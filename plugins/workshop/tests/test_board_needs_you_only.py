"""Needs you holds only what needs the person: each row has its number, and what waits by itself has a section of its own."""

import isolation  # noqa: F401
import json
import re
import unittest
from unittest import mock

from board_acceptance_world import DELIVERY, HOUR, NOW, OPERATE, REVIEW, WIDTH, World, url
from test_board_needs_you_acceptance import Everything
from workshop.engine_base import BASES, CANCELLED, DROPPED, LANDING, MERGING, VERDICTS, commit_key, pr_key

LANDS = '[lead]\nact = ["land", "merge"]\n[repos.r.without_me]\nmerge = ["S-low"]\n'
LISTS = {"Now": NOW, "Delivery": DELIVERY, "Review": REVIEW, "Operate": OPERATE}


class Numbered(World):
    def decisions(self):
        code, out = self.cli("needs-you", "--json")
        self.assertEqual(code, 0)
        return json.loads(out)["decisions"]

    def numbers(self, board, tab):
        """The number each row under Needs you starts with, by what the row stands for."""
        found = {}
        for line in self.section(self.listing(board, tab), "Needs you"):
            number = re.match(r" +(\d+) ", line.text)
            self.assertIsNotNone(number, line.text)
            found[self.who(line.ref)] = int(number[1])
        return found


class SameNumbers(Everything, Numbered):
    def test_every_row_on_every_tab_has_the_number_needs_you_gives(self):
        self.pr(500, move="done", mine=True, state="merged")
        self.store.write(BASES, {url(500): {"repo": "r", "slug": "o/r", "branch": "main", "commit": "c1", "at": self.now, "red": ["ci"], "red_at": self.now, "done": True}})
        board = self.look()
        listed = {url(one["ref"].rsplit("/", 1)[-1]) if "/pull/" in one["ref"] else self.thing(one["ref"].split("/", 1)[1]): one["number"] for one in self.decisions()}
        everywhere = {}
        for tab in (DELIVERY, REVIEW, OPERATE):
            everywhere |= self.numbers(board, tab)
        now = self.numbers(board, NOW)
        self.assertEqual({thing: number for thing, number in now.items() if thing != "r/prep-5"}, everywhere)
        self.assertEqual(now, {thing: listed[thing] for thing in now})
        self.assertEqual(set(now), set(listed))
        self.assertLessEqual({url(500), url(200), url(106)}, set(now))
        self.add("999", stands="stop", reason="Another stop.")
        self.log("999", "stop", 0)
        self.assertEqual({thing: number for thing, number in self.numbers(self.look(), NOW).items() if thing != "r/999"}, now, "each keeps its number")


class Folded(Numbered):
    def test_a_draft_with_a_reply_that_waits_has_the_number_of_the_reply(self):
        self.add("104", stands="finished", pr=url(104))
        self.add("reply-104", stands="finished", replying=True, pr=url(104))
        self.pr(104, mine=True, state="draft")
        board = self.look()
        reply = next(one["number"] for one in self.decisions() if one["ref"] == "r/reply-104")
        self.assertEqual(self.numbers(board, DELIVERY), {url(104): reply})
        self.assertEqual(self.under(self.listing(board, DELIVERY), "Needs you"), [("r", "reply-104")], "its keys go to the reply")


class MergesItself(Numbered):
    extra = LANDS

    def setUp(self):
        super().setUp()
        self.add("926", stands="finished", pr=url(926), quiet=0.1)
        self.log("926", "profiled", 0.1, cell="S-low", size="S", sized_by="label", risk="low", rated_by="label", decided="workshop", floor="")
        self.pr(926, mine=True, state="draft")

    def verdict(self, kind, why="its reason", ago=60, number=926):
        self.store.write(VERDICTS, {"at": self.now - ago, "prs": {url(number): {"kind": kind, "why": why}}})

    def sorted_into(self, tab=DELIVERY):
        """The section the draft is in, and its row. No look at it asks GitHub anything."""
        with mock.patch("workshop.shell.run", side_effect=AssertionError("a call")), mock.patch("workshop.tools.run", side_effect=AssertionError("a call")):
            lines = self.listing(self.board(), tab)
        return next(((title, line.text) for title in ("Needs you", "Merging by itself", "On hold", "With agents", "With people") for line in self.section(lines, title) if self.who(line.ref) == url(926)), ("", ""))

    def merges_itself(self, why):
        for tab in (DELIVERY, NOW):
            title, text = self.sorted_into(tab)
            self.assertEqual(title, "Merging by itself")
            self.assertIn(why, text)
            self.assertNotRegex(text, r"^ +\d")

    def test_each_reason_from_saved_state(self):
        for kind, why in (("wait", "its checks haven't passed"), ("wait", "the checks on main haven't all passed"), ("wait", "another merge in this repo goes first")):
            with self.subTest(why):
                self.verdict(kind, why)
                self.merges_itself(why[:39])
        self.pr(926, mine=True, state="draft", checks="FAILURE")
        self.merges_itself("checks red")

    def test_the_work_item_below_it(self):
        self.change("926", below="1132")
        self.verdict("held", "it sits on 1132")
        self.merges_itself("after 1132")

    def test_a_reply_under_way(self):
        self.add("reply-926", stands="working", replying=True, pr=url(926))
        self.verdict("held", "reply-926 isn't finished with it")
        self.merges_itself("reply-926 isn't finished with it")

    def test_a_narrow_list_says_why_before_the_title(self):
        self.verdict("wait", "the base is red")
        row = next(line.text for line in self.section(self.listing(self.board(), DELIVERY, 90), "Merging by itself"))
        self.assertIn("(the base is red) Work item 926", row)

    def test_what_the_tick_leaves_needs_you_until_it_can_merge_again(self):
        for kind in ("leave", "refuse"):
            with self.subTest(kind):
                self.verdict(kind)
                self.assertEqual(self.sorted_into()[0], "Needs you")
        self.verdict("wait")
        self.assertEqual(self.sorted_into()[0], "Merging by itself")

    def test_a_dropped_go_and_a_cancel_need_you(self):
        self.verdict("wait")
        self.store.write(DROPPED, {url(926): {"why": "Checks failed.", "run": "", "told": True}})
        self.assertEqual(self.sorted_into()[0], "Needs you")
        self.store.write(DROPPED, {})
        self.store.write(CANCELLED, {url(926): "it waits for a new go from you"})
        self.assertEqual(self.sorted_into()[0], "Needs you")

    def test_no_verdict_yet(self):
        self.assertEqual(self.sorted_into()[0], "Merging by itself", "it finished 6 minutes ago")
        self.now += HOUR
        self.assertEqual(self.sorted_into()[0], "Needs you", "no tick has run since")

    def test_a_schedule_that_stopped_hides_nothing(self):
        self.verdict("wait", ago=16 * 60)
        self.assertEqual(self.sorted_into()[0], "Needs you")

    def test_a_pr_the_tick_marked_ready_stays_and_one_you_marked_does_not(self):
        self.change("926", opened=True)
        self.pr(926, move="others", mine=True, state="awaiting review")
        self.verdict("wait")
        self.assertEqual(self.sorted_into(REVIEW)[0], "With people")
        self.store.write(LANDING, {url(926): {"head": "", "ready": "head926"}})
        self.assertEqual(self.sorted_into(REVIEW)[0], "Merging by itself")

    def test_a_dropped_go_on_a_pr_with_people_needs_you(self):
        self.change("926", opened=True)
        self.pr(926, move="others", mine=True, state="awaiting review")
        self.store.write(DROPPED, {url(926): {"why": "Checks failed.", "run": "", "told": True}})
        title, text = self.sorted_into(REVIEW)
        self.assertEqual(title, "Needs you")
        self.assertRegex(text, r"^ +\d+ . merge .*Merge it\?")

    def ask(self):
        """The decision `needs-you` gives for the PR itself, or nothing."""
        return next((one for one in self.decisions() if one["ref"] == url(926)), None)

    def needs_you_with_its_number(self, tab):
        title, text = self.sorted_into(tab)
        self.assertEqual(title, "Needs you")
        self.assertRegex(text, rf"^ +{self.ask()['number']} . merge ")

    def marked_ready(self):
        self.change("926", opened=True)
        self.pr(926, move="others", mine=True, state="awaiting review")
        self.store.write(LANDING, {url(926): {"head": "", "ready": "head926"}})

    def waiting_merge(self, **how):
        self.store.write(MERGING, {url(926): {"approved": "a", "from": "a", "branch": "main", "checks": [], "since": self.now, "rounds": 1, "run": "", **how}})

    def test_a_pr_the_tick_marked_ready_and_then_left_needs_you(self):
        self.marked_ready()
        self.verdict("leave", "it was pushed to since")
        self.needs_you_with_its_number(REVIEW)
        self.assertIn("it was pushed to since", self.ask()["why_now"])
        self.verdict("wait")
        self.store.write(CANCELLED, {url(926): "you cancelled its merge"})
        self.needs_you_with_its_number(REVIEW)

    def test_a_pr_nobody_has_to_review_needs_you_until_it_merges_by_itself(self):
        self.change("926", opened=True)
        self.pr(926, move="you", mine=True, state="ready to merge")
        self.needs_you_with_its_number(REVIEW)
        self.waiting_merge()
        self.assertEqual((self.sorted_into(REVIEW)[0], self.ask()), ("Merging by itself", None))

    def test_a_pr_you_marked_ready_is_not_left_to_you(self):
        self.change("926", opened=True)
        self.pr(926, move="others", mine=True, state="awaiting review")
        self.verdict("leave")
        self.assertEqual((self.sorted_into(REVIEW)[0], self.ask()), ("With people", None))

    def test_a_waiting_merge_of_the_tick_that_it_leaves_needs_you(self):
        self.verdict("leave")
        self.waiting_merge(tick=True)
        self.assertEqual(self.sorted_into()[0], "Needs you")
        self.assertRegex(self.sorted_into()[1], r"^ +\d+ ")
        self.marked_ready()
        self.needs_you_with_its_number(REVIEW)

    def test_your_own_go_still_merges_by_itself_over_a_leave(self):
        self.marked_ready()
        self.verdict("leave")
        self.waiting_merge()
        self.assertEqual((self.sorted_into(REVIEW)[0], self.ask()), ("Merging by itself", None))

    def test_your_turn_on_a_pr_needs_you_while_the_run_is_running(self):
        self.change("926", opened=True)
        self.pr(926, move="others", mine=True, state="awaiting review")
        self.add("reply-926", stands="working", replying=True, pr=url(926), your_turn=True)
        board = self.look()
        self.assertIn(url(926), self.numbers(board, REVIEW))
        self.assertEqual(self.sidebar("reply-926").split(" $")[0], "held")

    def test_a_cancelled_pr_that_has_since_merged_asks_nothing(self):
        self.marked_ready()
        self.store.write(CANCELLED, {url(926): "you cancelled its merge"})
        self.pr(926, move="done", mine=True, state="merged")
        self.assertIsNone(self.ask())
        self.assertNotEqual(self.sorted_into(REVIEW)[0], "Needs you")

    def test_a_cancelled_pr_gone_from_the_snapshot_asks_nothing_once_its_row_settles(self):
        self.store.write(CANCELLED, {url(900): "you cancelled its merge"})
        self.assertNotIn(url(900), [one["ref"] for one in self.decisions()])

    def test_a_row_the_snapshot_has_not_got_yet_still_has_its_number(self):
        self.change("926", opened=True)
        self.drop_pr(926)
        self.store.write(CANCELLED, {url(926): "you cancelled its merge"})
        title, text = self.sorted_into(REVIEW)
        self.assertEqual(title, "Needs you")
        self.assertRegex(text, rf"^ +{self.ask()['number']} ")

    def test_a_dropped_go_on_a_pr_with_changes_requested_is_one_decision(self):
        self.change("926", opened=True)
        self.pr(926, move="you", mine=True, state="changes requested")
        self.store.write(DROPPED, {url(926): {"why": "a check failed"}})
        (one,) = [one for one in self.decisions() if one["ref"] == url(926)]
        self.assertEqual(one["kind"], "respond")
        self.assertIn("Your go on #926 was dropped: a check failed", one["why_now"])

    def test_needs_you_still_numbers_it_and_decide_still_answers(self):
        self.verdict("wait")
        self.assertEqual(self.needs_you_json(), [("r", "926")])
        one = self.decisions()[0]
        self.assertEqual((one["kind"], self.cli("decide", str(one["number"]), "fine")[0]), ("draft", 0))

    def test_no_notice_and_no_sidebar_word_of_yours(self):
        self.verdict("wait")
        self.look()
        self.now += 0.75 * HOUR
        self.verdict("wait")
        self.look()
        self.assertEqual((self.reminded(), self.sidebar("926")), (set(), "merging"))


class HeldBySecondCheck(Numbered):
    """A PR you marked ready, which GitHub says can merge."""

    repo_extra = 'second_check = ["medium", "high"]'

    def setUp(self):
        super().setUp()
        self.add("926", stands="finished", pr=url(926), quiet=0.1, opened=True)
        self.pr(926, mine=True, state="approved", repo="named-otherwise-on-github")

    def ask(self, records):
        self.store.write("second-checks.json", records)
        (one,) = [one for one in self.decisions() if one["ref"] == url(926)]
        return one["recommendation"]["option"], one["why_now"], len(one["options"])

    def test_what_the_check_holds_is_the_reason_and_nothing_is_recommended(self):
        mine = pr_key(url(926))
        for records, why in (
            ({mine: {"verdict": "not safe", "head": "head926"}}, "its second check says not safe"),
            ({mine: {"checking": "head926"}}, "its second check gave no verdict"),
            ({mine: {"verdict": "safe", "head": "old"}}, "its second check is of another commit"),
            ({commit_key("head926"): {"verdict": "not safe"}}, "its second check says not safe"),
        ):
            with self.subTest(why, records=records):
                self.assertEqual(self.ask(records), (None, [f"Workshop holds it: {why}."], 1))
        self.assertEqual(self.ask({mine: {"verdict": "safe", "head": "head926"}}), (1, ["It's ready to merge."], 1))

    def test_a_repo_with_no_second_check_is_not_held(self):
        self.repo_extra = ""
        self.configure()
        self.assertEqual(self.ask({pr_key(url(926)): {"verdict": "not safe", "head": "head926"}})[0], 1)


class OffInConfig(Numbered):
    def test_a_draft_needs_you_and_your_own_go_still_merges_by_itself(self):
        self.add("926", stands="finished", pr=url(926), quiet=0.1)
        self.pr(926, mine=True, state="draft")
        self.store.write(VERDICTS, {"at": self.now, "prs": {url(926): {"kind": "wait", "why": "x"}}})
        self.assertEqual(self.under(self.listing(self.board(), DELIVERY), "Needs you"), [("r", "926")])
        self.store.write(MERGING, {url(926): {"approved": "a", "from": "a", "branch": "main", "checks": [], "since": self.now, "rounds": 1, "run": ""}})
        lines = self.listing(self.board(), DELIVERY)
        self.assertEqual((self.under(lines, "Needs you"), self.under(lines, "Merging by itself")), ([], [("r", "926")]))

    def test_a_run_whose_listed_merge_waits_needs_nothing(self):
        self.add("7", stands="wait", reason="Merge these?")
        self.store.write(MERGING, {url(9): {"approved": "a", "from": "a", "branch": "main", "checks": [], "since": self.now, "rounds": 1, "run": "r/7"}})
        self.assertEqual(self.under(self.listing(self.board(), DELIVERY), "Merging by itself"), [("r", "7")])


class Parked(Numbered):
    def test_a_hold_stops_a_stopped_run_and_a_finished_one_until_it_ends(self):
        self.add("838", stands="stop", reason="The tests fail.")
        self.add("926", stands="finished", pr=url(926))
        self.pr(926, mine=True, state="draft")
        for key in ("838", "926"):
            with self.subTest(key):
                self.assertEqual(self.cli("hold", key, "the", "Principal", "redoes", "it")[0], 0)
                board = self.look()
                for tab in (DELIVERY, NOW):
                    row = next(line.text for line in self.section(self.listing(board, tab), "On hold"))
                    self.assertIn("the Principal redoes it", row)
                    self.assertNotIn(("r", key), self.under(self.listing(board, tab), "Needs you"))
                self.assertEqual(self.sidebar(key).split(" $")[0], "held")
                self.assertIn(("r", key), self.needs_you_json())
                self.assertEqual(self.cli("hold", "off", key)[0], 0)
                self.assertIn(("r", key), self.under(self.listing(self.look(), DELIVERY), "Needs you"))
                self.assertEqual(self.under(self.listing(self.board(), DELIVERY), "On hold"), [])

    def test_a_held_draft_whose_reply_waits_to_be_posted_needs_you(self):
        self.add("926", stands="finished", pr=url(926), hold_reason="later")
        self.add("reply-926", stands="finished", replying=True, pr=url(926))
        self.pr(926, mine=True, state="draft")
        lines = self.listing(self.board(), DELIVERY)
        self.assertEqual((self.under(lines, "Needs you"), self.under(lines, "On hold")), ([("r", "reply-926")], []))
        self.assertEqual(self.numbers(self.board(), DELIVERY), {url(926): next(one["number"] for one in self.decisions() if one["ref"] == "r/reply-926")})

    def test_an_answer_moves_on_past_a_held_run(self):
        self.add("1", stands="wait", reason="x", hold_reason="later")
        self.add("2", stands="wait", reason="Which?")
        self.add("9", stands="working")
        board = self.board()
        board.follow = {"r/9": None}
        board.follow_up()
        self.assertEqual(board.picked, ("r", "2"))

    def test_now_says_nothing_needs_you_with_only_a_held_run(self):
        shown = "\n".join(line.text for line in self.listing(self.board(), NOW))
        self.assertIn("Nothing needs you.", shown)
        self.assertNotRegex(shown, "Merging by itself|Parked")
        self.add("838", stands="stop", reason="x", hold_reason="later")
        shown = "\n".join(line.text for line in self.listing(self.board(), NOW, WIDTH))
        self.assertIn("Nothing needs you.", shown)
        self.assertRegex(shown, "─ On hold 1 ")


if __name__ == "__main__":
    unittest.main()
