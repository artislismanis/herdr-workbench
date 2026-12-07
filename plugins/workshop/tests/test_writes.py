import unittest
from unittest import mock

from fakes import Case

from workshop.engine_base import PENDING
from workshop.shell import ToolError
from workshop.sources import Comment, GitHubSource, JiraSource
from workshop.tick import tick

CFG = {"repos": {}}


class Pending(Case):
    def waiting(self):
        return self.engine.store.read(PENDING).get("writes", [])

    def logged(self, kind):
        return [e for e in self.engine.store.history() if e["type"] == kind]

    def run_of(self):
        run = self.start()
        self.source.reports.clear()
        self.source.sent.clear()
        self.source.moves.clear()
        return run

    def later(self, seconds=3 * 3600):
        self.now += seconds
        self.engine.retry_writes()

    def test_a_failed_move_is_retried_on_the_next_tick(self):
        self.source.move_fails = True
        self.start()
        self.assertEqual([(e["kind"], e.get("move")) for e in self.waiting()], [("move", "working"), ("comment", None)])
        self.source.move_fails = False
        self.now += 300
        self.throttle.hold_new, self.throttle.working = lambda active: "", lambda: False
        tick(self.engine, CFG)
        self.assertEqual(self.source.moves, ["working"])
        self.assertEqual(self.waiting(), [])
        self.assertEqual(len(self.logged("write_retried")), 1)

    def test_a_comment_that_landed_but_timed_out_is_not_posted_twice(self):
        run = self.run_of()

        def lands_then_times_out(key, text):
            self.source.said.append(Comment(self.now, True, "me", text))
            raise ToolError("timed out")

        with mock.patch.object(self.source, "report", lands_then_times_out):
            self.engine._post(run, "Hello")
        self.later()
        self.assertEqual(self.source.sent, [])
        self.assertEqual(self.waiting(), [])

    def test_someone_quoting_the_marker_does_not_count(self):
        run = self.run_of()
        self.source.report_fails = True
        self.engine._post(run, "Hello")
        self.source.said.append(Comment(self.now, False, "them", self.waiting()[0]["text"]))
        self.source.report_fails = False
        self.later()
        self.assertEqual(self.source.reports, ["[ai] Hello"])

    def test_ten_failures_notify_once(self):
        run = self.run_of()
        self.source.report_fails = True
        self.engine._post(run, "Hello")
        for _ in range(12):
            self.later()
        told = [n for n in self.tools.notes if "couldn't update the ticket" in n]
        self.assertEqual(len(told), 1)
        self.assertEqual(len(self.logged("write_gave_up")), 1)
        self.assertEqual((self.waiting()[0]["tries"], self.waiting()[0]["gave_up"]), (10, True))

    def test_nothing_is_retried_before_its_time(self):
        run = self.run_of()
        self.source.report_fails = True
        self.engine._post(run, "Hello")
        self.later(59)
        self.assertEqual(self.waiting()[0]["tries"], 1)
        self.later(1)
        self.assertEqual(self.waiting()[0]["tries"], 2)

    def test_a_newer_move_replaces_a_pending_one(self):
        run = self.run_of()
        self.source.move_fails = True
        self.engine._move(run, "blocked")
        self.source.move_fails = False
        self.engine._move(run, "review")
        self.later()
        self.assertEqual(self.source.moves, ["review"])
        self.assertEqual(self.waiting(), [])

    def test_a_later_comment_waits_behind_a_pending_one(self):
        run = self.run_of()
        self.source.report_fails = True
        self.engine._post(run, "One")
        self.engine._post(run, "Two")
        self.assertEqual([e["tries"] for e in self.waiting()], [2, 0])
        self.source.report_fails = False
        self.later()
        self.assertEqual(self.source.reports, ["[ai] One", "[ai] Two"])

    def test_a_given_up_write_goes_with_the_tickets_next_one(self):
        run = self.run_of()
        self.source.report_fails = True
        self.engine._post(run, "One")
        for _ in range(10):
            self.later()
        self.source.report_fails = False
        self.engine._post(run, "Two")
        self.assertEqual(self.source.reports, ["[ai] One", "[ai] Two"])
        self.assertEqual(self.waiting(), [])

    def test_a_given_up_write_does_not_hold_back_the_ticks_others(self):
        run = self.run_of()
        self.source.report_fails = True
        self.engine._post(run, "One")
        for _ in range(10):
            self.later()
        self.engine._move(run, "review")  # tries the comment first, so the move waits
        self.later()
        self.assertEqual(self.source.moves, ["review"])

    def test_a_write_whose_run_has_gone_is_dropped(self):
        run = self.run_of()
        self.source.report_fails = True
        self.engine._post(run, "Hello")
        self.engine.store.path("repo", "DE-1").unlink()
        self.later()
        self.assertEqual(self.waiting(), [])
        self.assertEqual(len(self.logged("write_dropped")), 1)

    def test_a_move_that_landed_is_not_sent_again(self):
        run = self.run_of()
        self.source.move_fails = True
        self.engine._move(run, "review")
        self.source.at = lambda key, move: True
        self.later()
        self.assertEqual(self.waiting(), [])


class Sources(unittest.TestCase):
    def jira(self):
        return JiraSource("repo", "ai", [], {"base_url": "https://j.test", "email": "me@j.test", "token": "t", "moves": {"review": "In Review"}})

    def test_a_jira_ticket_at_its_target_needs_no_move(self):
        status = {"fields": {"status": {"name": "In Review"}}}
        with mock.patch.object(JiraSource, "_call", return_value=status) as call:
            self.assertTrue(self.jira().at("DE-1", "review"))
        call.assert_called_once_with("GET", "issue/DE-1?fields=status")

    def test_the_marker_reaches_jira_as_a_plain_line(self):
        with mock.patch.object(JiraSource, "_call") as call:
            self.jira().report("DE-1", "[ai] Hello\n\n<!-- workshop:abc123 -->")
        self.assertTrue(call.call_args.args[2]["body"].endswith("Hello\n\nref abc123"))

    def test_a_github_merge_has_landed_once_the_issue_is_closed(self):
        source = GitHubSource(mock.Mock(), "ai")
        with mock.patch.object(source, "labels", return_value=["ai-merged"]), mock.patch.object(source, "closed", side_effect=[False, True]):
            self.assertEqual([source.at("1", "merged"), source.at("1", "merged")], [False, True])
        with mock.patch.object(source, "labels", return_value=["ai-working"]):
            self.assertFalse(source.at("1", "review"))


if __name__ == "__main__":
    unittest.main()
