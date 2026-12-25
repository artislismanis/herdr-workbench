import isolation  # noqa: F401
import unittest
from unittest import mock

from workshop.backlog import SNAPSHOT  # noqa: F401
from workshop.board import DELIVERY, NOW, OPERATE, REVIEW
from workshop.settle import SETTLED, SNOOZED
from board_fakes import WIDE, joined, pr
from test_board_regression import GATED, HOUR, MERGED, Standing, make


class StaleAsks(Standing):
    def stale(self):
        helper = make("reply-723", "wait", pr="u", replying=True, reason="Which?")
        delivery = make("5", "wait", pr="v", opened=True, pipeline=GATED, step=1, reason="Merge?")
        return helper, delivery, [pr("u", mine=True, **MERGED), pr("v", mine=True, **MERGED)]

    def test_a_settle_holds_once_the_merged_pr_leaves_the_snapshot(self):
        helper, delivery, prs = self.stale()
        self.put(helper, delivery, prs=prs)
        self.board.waiting()
        self.assertEqual(set(self.store.read(SETTLED)), {"r/reply-723", "r/5"})
        self.put(helper, delivery, prs=[])
        self.assertEqual(self.board.waiting(), [])

    def test_the_sidebar_never_says_decide_for_a_settled_run(self):
        helper, delivery, prs = self.stale()
        self.put(helper, delivery, prs=prs)
        self.assertEqual(self.board.sidebar(helper), "settled")

    def test_a_settle_ends_if_the_run_starts_again(self):
        helper, delivery, prs = self.stale()
        self.put(helper, delivery, prs=prs)
        self.board.waiting()
        helper.stands = "working"
        self.put(helper, delivery, prs=prs)
        self.board.waiting()
        self.assertNotIn("r/reply-723", self.store.read(SETTLED))


class ByTime(Standing):
    def test_a_done_run_with_no_open_pr_settles_after_done_hours_and_stays_a_full_window(self):
        self.put(make("9", "finished"), moved=["9"])
        self.assertNotIn("Done lately", self.screen(DELIVERY))
        self.assertIn("With people 1", self.screen(DELIVERY))
        self.clock[0] = self.now + 30 * HOUR
        self.assertIn("Done lately 1", self.screen(DELIVERY))
        self.assertNotIn("With people", self.screen(DELIVERY))
        self.clock[0] = self.now + (30 + 23) * HOUR
        self.assertIn("Done lately 1", self.screen(DELIVERY))
        self.clock[0] = self.now + (30 + 25) * HOUR
        self.assertNotIn("Done lately", self.screen(DELIVERY))

    def test_what_waits_on_a_person_never_settles_by_time(self):
        draft = make("9", "finished", pr="u")
        data = make("10", "wait", on_data=True, merged_by="me", deployed="prod", pr="v", opened=True)
        preprod = make("11", "finished", deployed="preprod", merged_by="me", pr="x", opened=True)
        reviewers = make("12", "finished", pr="w", opened=True)
        self.put(draft, data, preprod, reviewers, prs=[pr("w", mine=True, move="others", state="awaiting review"), pr("u", mine=True, move="you", state="draft")], moved=["9", "10", "11", "12"])
        self.clock[0] = self.now + 30 * HOUR
        self.board.waiting()
        self.assertEqual(self.store.read(SETTLED), {})


class StoppedAgain(Standing):
    def settled_done(self, key="9"):
        found = make(key, "finished")
        with mock.patch("workshop.store.now", return_value="2026-01-01T00:00:00Z"):
            self.put(found, moved=[key])
        self.board.waiting()
        self.assertIn(f"r/{key}", self.store.read(SETTLED))
        return found

    def stop(self, found, status, prs=()):
        found.stands, found.reason = status, "Broke"
        self.store.note("r", found.key, status, reason="Broke")
        self.put(found, prs=prs)

    def test_a_settled_run_that_stops_without_running_is_back_and_stays(self):
        for key, status in (("9", "stop"), ("10", "wait")):
            with self.subTest(status):
                found = self.settled_done(key)
                self.stop(found, status)
                for _ in range(3):
                    self.assertIn(("r", key), [w.ref for w in self.board.waiting()])
                    self.assertIn(("r", key), self.under(NOW))
                    self.assertNotEqual(self.board.sidebar(found), "settled")
                    self.assertNotIn(f"r/{key}", self.store.read(SETTLED))

    def test_a_landed_run_that_is_held_stays_settled(self):
        self.put(make("9", "stop", landed="closed", reason="Broke"))
        self.store.write(SETTLED, {"r/9": 1.0})
        self.store.note("r", "9", "stop", reason="Broke")
        for _ in range(3):
            self.board.seen = None
            self.board.reload()
            self.assertEqual(self.board.waiting(), [])
            self.assertIn("r/9", self.store.read(SETTLED))

    def test_an_ask_that_stopped_in_the_second_it_settled_stays_settled(self):
        helper = make("reply-723", "wait", pr="u", replying=True, reason="Which?")
        self.clock[0] = 1000.5
        delivery = make("5", "wait", pr="v", opened=True, pipeline=GATED, step=1, reason="Merge?")
        with mock.patch("workshop.store.now", return_value="1970-01-01T00:16:40+00:00"):
            for found in (helper, delivery):
                self.store.note("r", found.key, "wait", reason=found.reason)
        for prs in ([pr("u", mine=True, **MERGED), pr("v", mine=True, **MERGED)], []):
            self.put(helper, delivery, prs=prs)
            for _ in range(3):
                self.board.seen = None
                self.board.reload()
                self.assertEqual(self.board.waiting(), [])
                self.assertEqual(set(self.store.read(SETTLED)), {"r/reply-723", "r/5"})


class Snoozing(Standing):
    def asking(self):
        found = make("1", "wait", reason="Which?")
        self.put(found)
        return found

    def test_a_snoozed_ask_leaves_needs_you_and_the_counts_and_comes_back(self):
        self.asking()
        self.board.snooze(("r", "1"), "hour")
        self.assertEqual(self.board.waiting(), [])
        self.assertIn("Snoozed 1", self.screen(NOW))
        self.assertEqual(self.board.sidebar(self.board.runs[0]), "snoozed")
        self.clock[0] = self.now + 2 * HOUR
        self.assertEqual([w.ref for w in self.board.waiting()], [("r", "1")])

    def test_z_on_a_row_asks_how_long(self):
        self.asking()
        self.board.press(ord("z"))
        text = joined(self.board.note(WIDE))
        self.assertTrue(all(word in text for word in ("hour", "working day", "changes")))
        self.board.press(10)
        self.assertEqual(self.board.waiting(), [])


class Folding(Standing):
    def test_helpers_fold_under_their_work_item_and_name_themselves(self):
        delivery = make("5", "finished", pr="u")
        helper = make("reply-5", "wait", pr="u", replying=True, reason="Which?")
        self.put(delivery, helper, prs=[pr("u", mine=True, state="draft")])
        self.assertEqual(self.under(DELIVERY, "Needs you"), [("r", "reply-5")])
        for width in (80, 120):
            self.board.tab = DELIVERY
            self.assertIn("[reply]", joined(self.board.lines(width)))
        self.assertEqual(self.under(REVIEW), [])

    def test_the_row_of_a_run_with_a_pr_has_both_numbers(self):
        url, other = "https://github.com/o/r/pull/1112", "https://github.com/o/r/pull/1113"
        draft, opened = make("1099", "finished", pr=url), make("1100", "finished", pr=other, opened=True)
        helper = make("reply-1100", "wait", pr=other, replying=True, reason="Which?")
        self.put(draft, opened, prs=[pr(url, mine=True, state="draft", number=1112), pr(other, mine=True, state="approved", number=1113)])
        self.assertIn(" r/1099 #1112 ", self.screen(DELIVERY))
        self.assertIn(" r/1100 #1113 ", self.screen(REVIEW))
        self.put(draft, opened, helper, prs=[pr(url, mine=True, state="draft", number=1112), pr(other, mine=True, state="approved", number=1113)])
        folded = self.screen(REVIEW)
        self.assertIn(" r/1100 #1113 ", folded)
        self.assertIn("[reply]", folded)
        self.assertNotIn("r/reply-1100", folded)

    def test_the_row_of_your_pr_says_what_holds_its_merge(self):
        draft = make("5", "finished", pr="u")
        for fields, held in (
            ({"state": "draft", "checks": "FAILURE"}, "(checks red, no approval) "),
            ({"state": "draft", "checks": "PENDING", "reviews": {"ann": "APPROVED"}}, "(checks pending) "),
            ({"state": "approved", "threads": 2}, "(2 open threads) "),
        ):
            with self.subTest(held):
                self.put(draft, prs=[pr("u", mine=True, **fields)])
                self.board.tab = DELIVERY if fields["state"] == "draft" else REVIEW
                self.assertIn(held, joined(self.board.lines(WIDE)))

    def test_a_row_says_a_merge_order_and_a_layer_below(self):
        self.put(make("5", "finished", pr="u", below="4", merge_after="The release."), prs=[pr("u", mine=True, state="draft", reviews={"ann": "APPROVED"})])
        self.board.tab = DELIVERY
        self.assertIn("(after 4, merge order) ", joined(self.board.lines(WIDE)))

    def test_a_repo_set_to_admin_and_someone_elses_pr_name_no_approval(self):
        for fields, admin in (({"mine": True, "state": "draft"}, True), ({"mine": False, "state": "draft", "checks": "FAILURE"}, False)):
            with self.subTest(admin=admin):
                self.board.cfg = {"repos": {"u": {"merge": "admin"} if admin else {}}}
                self.put(make("5", "finished", pr="u"), prs=[pr("u", **fields)])
                for tab in (NOW, DELIVERY):
                    self.board.tab = tab
                    self.assertNotIn("(", joined(self.board.lines(WIDE)).replace("(s)", ""))


class Numbers(Standing):
    def test_the_filter_finds_a_finished_run_by_either_number_on_every_tab(self):
        urls = [f"https://github.com/o/r/pull/{n}" for n in (1112, 1113, 1114)]
        draft, opened = make("1099", "finished", pr=urls[0]), make("1100", "finished", pr=urls[1], opened=True)
        merged = make("1101", "finished", pr=urls[2], landed="merged", merged_by="me")
        prs = [pr(urls[0], mine=True, state="draft", number=1112), pr(urls[1], mine=True, state="approved", number=1113), pr(urls[2], mine=True, number=1114, **MERGED)]
        self.put(draft, opened, merged, prs=prs, moved=["1099", "1100", "1101"])
        for tab, work_item, number in ((NOW, "1099", "1112"), (NOW, "1100", "1113"), (DELIVERY, "1099", "1112"), (REVIEW, "1100", "1113"), (OPERATE, "1101", "1114")):
            for typed in (work_item, number, f"#{number}"):
                with self.subTest(tab=tab, typed=typed):
                    self.board.tab, self.board.filter = tab, typed
                    self.assertIn(f"r/{work_item} #{number}", joined(self.board.lines(WIDE)))


class OneList(Standing):
    def everything(self):
        runs = [
            make("1", "stop", reason="Broke"),
            make("2", "wait", reason="Which?", on_data=True, merged_by="me", deployed="prod", pr="v", opened=True),
            make("3", "wait", pipeline=GATED, step=1, reason="Release?", merged_by="me", pr="w", opened=True),
            make("4", "finished", pr="d"),
            make("5", "working"),
            make("prep-6", "wait", preparing=True, your_turn=True),
            make("reply-7", "wait", pr="x", replying=True, reason="Reply?"),
            make("pr-8", "finished", pr="y", reviewing=True),
            make("9", "wait", pr="z", opened=True, reason="Merge?"),
        ]
        prs = [pr("x", mine=True, state="comments to address"), pr("y"), pr("q", mine=True, state="approved"), pr("z", mine=True, state="approved"), pr("w", mine=True, **MERGED), pr("v", mine=True, **MERGED)]
        return runs, prs

    def test_every_tab_counts_the_rows_under_its_needs_you_and_now_holds_them_all(self):
        runs, prs = self.everything()
        self.put(*runs, prs=prs)
        total = 0
        for tab, name in ((DELIVERY, "Delivery"), (REVIEW, "Review"), (OPERATE, "Operate")):
            rows = self.under(tab)
            self.assertEqual(len(rows), self.counted(name), name)
            total += len(rows)
        now = self.under(NOW)
        self.assertEqual(len(now), len(self.board.waiting()))
        self.assertEqual(len(now), total + self.counted("Backlog"))
        self.assertEqual(len(set(now)), len(now))

    def counted(self, tab):
        return len([w for w in self.board.waiting() if w.tab == tab])

    def test_the_reminders_and_the_sidebar_read_the_same_set(self):
        runs, prs = self.everything()
        self.put(*runs, prs=prs)
        asked = {w.ref for w in self.board.waiting()}
        for found in self.board.runs:
            word = self.board.sidebar(found)
            inside = (found.repo, found.key) in asked or ("#pr", found.pr) in asked
            if not inside:
                self.assertNotIn(word, ("fix", "held"), found.key)
        self.assertEqual(self.board.sidebar(runs[0]), "held")


class Listing(Standing):
    def test_s_lists_done_lately_and_a_filter_still_finds_it(self):
        self.put(make("9", "finished", landed="closed"), moved=["9"])
        self.board.tab = DELIVERY
        self.assertNotIn("r/9", joined(self.board.lines(WIDE)))
        self.assertIn("Done lately 1", joined(self.board.lines(WIDE)))
        self.board.press(ord("s"))
        self.assertIn("r/9", joined(self.board.lines(WIDE)))
        self.board.press(ord("s"))
        self.board.filter = "r/9"
        self.assertIn("r/9", joined(self.board.lines(WIDE)))

    def test_operate_keeps_a_settled_run_for_three_days(self):
        self.put(make("9", "finished", landed="merged", merged_by="me", pr="u"), prs=[pr("u", mine=True, **MERGED)], moved=["9"])
        self.clock[0] = self.now + 70 * HOUR
        self.assertIn("Done lately 1", self.screen(OPERATE))
        self.clock[0] = self.now + 74 * HOUR
        self.assertNotIn("Done lately", self.screen(OPERATE))

    def test_a_run_on_a_pr_with_no_delivery_shows_as_before(self):
        review = make("pr-8", "finished", pr="y", reviewing=True)
        reply = make("reply-3", "finished", pr="x", replying=True)
        self.put(review, reply, prs=[pr("y"), pr("x", mine=True, state="comments to address")])
        self.assertEqual({ref for ref in self.under(REVIEW)}, {("#pr", "y"), ("#pr", "x")})


class Pile(Standing):
    def test_a_settled_run_is_out_of_the_pile_and_a_snoozed_one_is_in(self):
        from workshop.boardview import full_pile
        stale = make("1", "wait", pr="u", replying=True)
        asleep = make("2", "wait")
        self.put(stale, asleep, prs=[pr("u", mine=True, **MERGED)])
        self.board.snooze(("r", "2"), "hour")
        settled = {("r", "1")}
        self.assertEqual(full_pile(self.board.runs, [], 1, settled), "1 waiting on you")
        self.assertEqual(full_pile(self.board.runs, [], 2, settled), "")
        self.assertEqual(full_pile(self.board.runs, [], 2), "2 waiting on you")
