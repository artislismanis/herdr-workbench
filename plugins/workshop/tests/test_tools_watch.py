import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import Tools  # noqa: E402

CHECKS = [
    {"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "conclusion": "FAILURE", "detailsUrl": "d"},
    {"__typename": "StatusContext", "context": "lint", "state": "SUCCESS", "targetUrl": "t"},
]
SINGLE = {"state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE", "headRefOid": "abc", "statusCheckRollup": CHECKS}
SAID = {"reviews": {"nodes": []}, "comments": {"nodes": [{"databaseId": 1}]}, "reviewThreads": {"nodes": []}}


def url(number, repo="o/r"):
    return f"https://github.com/{repo}/pull/{number}"


def node(more=False):
    approval = {"state": "APPROVED", "createdAt": "", "commit": None, "author": {"login": "ana", "__typename": "User"}}
    contexts = {"pageInfo": {"hasNextPage": more}, "nodes": CHECKS}
    commits = {"nodes": [{"commit": {"statusCheckRollup": {"contexts": contexts}}}]}
    return {k: v for k, v in SINGLE.items() if k != "statusCheckRollup"} | SAID | {"commits": commits, "author": {"login": "me"}, "approvals": {"nodes": [approval]}}


def reply(*nodes):
    return {"data": {"viewer": {"login": "me"}, "repository": {f"p{n}": found for n, found in enumerate(nodes)}}}


class ReadWatched(unittest.TestCase):
    def read(self, urls, *replies, approvals=(), healths=None):
        patch = mock.patch("workshop.tools.run_json", side_effect=list(replies))
        self.gh = patch.start()
        self.addCleanup(patch.stop)
        self.tools = Tools()
        return self.tools.read_watched(urls, approvals, urls if healths is None else healths)

    def test_one_query_serves_a_prs_health_conversation_and_approvals(self):
        self.assertEqual(self.read([url(7)], reply(node()), approvals=[url(7)]), {})
        health = self.tools.health(url(7))
        self.assertEqual((self.tools.conversation(url(7)), self.tools.approvers(url(7))), (SAID | {"viewer": "me"}, ["ana"]))
        self.assertEqual((self.gh.call_count, self.tools.reads), (1, {"o/r": 1}))
        with mock.patch("workshop.tools.run_json", return_value=SINGLE):
            self.assertEqual(health, Tools().health(url(7)))

    def test_twenty_prs_take_one_query(self):
        urls = [url(n) for n in range(1, 21)]
        self.read(urls, reply(*(node() for _ in urls)))
        self.assertEqual(self.gh.call_args.args[-1].count("pullRequest(number:"), 20)
        self.assertEqual([self.tools.health(u)["head"] for u in urls], ["abc"] * 20)
        self.assertEqual(self.gh.call_count, 1)

    def test_each_github_repo_gets_its_own_query(self):
        self.read([url(1), url(2, "o/s"), url(1)], reply(node()), reply(node()))
        self.assertEqual((self.gh.call_count, self.tools.reads), (2, {"o/r": 1, "o/s": 1}))

    def test_a_pr_the_reply_lacks_or_with_more_checks_than_a_page_is_read_alone(self):
        self.read([url(1), url(2)], reply(None, node(more=True)), SINGLE, SINGLE)
        self.tools.health(url(1))
        self.tools.health(url(2))
        self.assertEqual(self.gh.call_count, 3)

    def test_only_a_pr_whose_health_is_asked_for_costs_its_checks(self):
        lean = {k: v for k, v in node().items() if k in ("reviews", "comments", "reviewThreads", "author", "approvals")}
        self.read([url(1), url(2)], reply(lean, node()), SINGLE | {"headRefOid": "live"}, healths=[url(2)])
        self.assertEqual(self.gh.call_args.args[-1].count("statusCheckRollup"), 1)
        self.assertEqual([self.tools.health(url(n))["head"] for n in (1, 2)], ["live", "abc"])
        self.assertEqual((self.tools.conversation(url(1))["viewer"], self.gh.call_count), ("me", 2))

    def test_an_empty_approval_list_is_still_a_warmed_read(self):
        self.read([url(1)], reply(node() | {"approvals": {"nodes": []}}), approvals=[url(1)])
        self.assertEqual((self.tools.approvers(url(1)), self.gh.call_count), ([], 1))

    def test_a_failed_query_seeds_nothing_and_leaves_the_other_repos(self):
        self.assertEqual(self.read([url(1), url(2, "o/s")], ToolError("502"), reply(node()), SINGLE), {"o/r": "502"})
        self.tools.health(url(2, "o/s"))
        self.tools.health(url(1))
        self.assertEqual(self.gh.call_count, 3)

    def test_a_reply_of_the_wrong_shape_fails_the_repo_and_seeds_nothing(self):
        bad = {k: v for k, v in node().items() if k != "commits"}
        self.assertEqual(list(self.read([url(1), url(2)], reply(node(), bad), SINGLE)), ["o/r"])
        self.tools.health(url(1))
        self.assertEqual(self.gh.call_count, 2)


if __name__ == "__main__":
    unittest.main()
