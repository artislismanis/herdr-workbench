import isolation  # noqa: F401
from datetime import UTC, datetime
import json
import random
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.backlog import ready_to_merge  # noqa: E402
from workshop.prs import COMMENTS, classify, fetch, searches  # noqa: E402
from workshop.shell import ToolError  # noqa: E402

ME = "me"


def price(query):
    """GitHub's own sum: the requests each connection would take if full, over 100, and never under 1."""
    body, _, fragment = query.partition("\nfragment pr on PullRequest ")
    fragment = re.sub(r"#.*", "", fragment).strip()[1:-1]
    body = body.replace("...pr", fragment)
    requests, sizes, size = 0, [1], 1
    for args, brace in re.findall(r"\(((?:\"(?:\\.|[^\"\\])*\"|[^()\"])*)\)|([{}])", body):
        if brace == "{":
            sizes.append(size)
        elif brace == "}":
            sizes.pop()
            size = sizes[-1]
        elif found := re.search(r"\b(?:first|last): (\d+)", args):
            requests, size = requests + sizes[-1], sizes[-1] * int(found[1])
        elif args.startswith("ids:"):
            size = len(json.loads(args[4:]))
        if brace == "{":
            size = sizes[-1]
    return max(round(requests / 100), 1)


def review(who, state, commit="head", kind="User"):
    return {"state": state, "body": "", "createdAt": "2026-10-31T00:00:00Z", "author": {"login": who, "__typename": kind}, "commit": {"oid": commit} if commit else None}


def pr(author=ME, reviews=(), draft=False, checks="SUCCESS", waiting=(), threads=(), url="u", comments=(), decision=None, base="main"):
    return {
        "reviewDecision": decision,
        "baseRefName": base,
        "number": 1,
        "title": "A change",
        "url": url,
        "isDraft": draft,
        "updatedAt": "2026-10-31T00:00:00Z",
        "author": {"login": author},
        "repository": {"name": "r"},
        "commits": {"nodes": [{"commit": {"oid": "head", "statusCheckRollup": {"state": checks} if checks else None}}]},
        "reviews": {"nodes": list(reviews)},
        "reviewRequests": {"nodes": [{"requestedReviewer": {"login": w}} for w in waiting]},
        "reviewThreads": {"nodes": [{"isResolved": t, "path": "a.py", "line": 3, "comments": {"nodes": [{"body": "why?", "author": {"login": "them"}}]}} for t in threads]},
        "comments": {"nodes": list(comments)},
    }


def move(*args, requested=False, **fields):
    found = classify(pr(*args, **fields), ME, requested)
    return found["move"], found["state"]


class Discussion(unittest.TestCase):
    def test_open_threads_come_first(self):
        found = classify(pr(threads=[True, False]), ME)["discussion"]
        self.assertEqual([t["resolved"] for t in found], [False, True])
        self.assertEqual(found[0]["said"], [{"who": "them", "text": "why?"}])

    def test_comments_and_what_reviews_said_read_in_order(self):
        said = review("them", "APPROVED") | {"body": "Looks good", "createdAt": "2026-10-31T02:00:00Z"}
        comment = {"body": "First", "createdAt": "2026-10-31T01:00:00Z", "author": {"login": "sam"}}
        self.assertEqual(classify(pr(reviews=[said, review("x", "APPROVED")], comments=[comment]), ME)["comments"], [{"who": "sam", "text": "First"}, {"who": "them", "text": "Looks good"}])

    def test_only_the_latest_comments_stay_and_a_deleted_account_is_fine(self):
        many = [{"body": str(n), "createdAt": f"2026-10-31T00:{n:02}:00Z", "author": None} for n in range(COMMENTS + 2)]
        found = classify(pr(comments=many), ME)["comments"]
        self.assertEqual(len(found), COMMENTS)
        self.assertEqual(found[-1], {"who": "ghost", "text": str(COMMENTS + 1)})


class MyPRs(unittest.TestCase):
    def test_a_draft_and_failing_checks_are_mine_to_act_on(self):
        self.assertEqual(move(draft=True), ("you", "draft"))
        self.assertEqual(move(checks="FAILURE"), ("you", "checks failing"))

    def test_waiting_for_a_first_review(self):
        self.assertEqual(move(waiting=["them"]), ("others", "awaiting review"))
        self.assertEqual(move(checks=""), ("others", "awaiting review"))

    def test_changes_requested_then_fixed_then_re_requested(self):
        asked = [review("them", "CHANGES_REQUESTED")]
        self.assertEqual(move(reviews=asked), ("you", "changes requested"))
        old = [review("them", "CHANGES_REQUESTED", "older")]
        self.assertEqual(move(reviews=old), ("you", "re-review"))
        self.assertEqual(move(reviews=old, waiting=["them"]), ("others", "re-review requested"))

    def test_asking_someone_else_isnt_a_re_request(self):
        old = [review("them", "CHANGES_REQUESTED", "older")]
        self.assertEqual(move(reviews=old, waiting=["other"]), ("you", "re-review"))

    def test_open_threads_then_approved(self):
        self.assertEqual(move(threads=[False, True]), ("you", "comments to address"))
        self.assertEqual(move(reviews=[review("them", "APPROVED")]), ("you", "approved"))

    def test_a_comment_without_approval_is_mine_until_i_push(self):
        self.assertEqual(move(reviews=[review("them", "COMMENTED")]), ("you", "comments to address"))
        self.assertEqual(move(reviews=[review("them", "COMMENTED", "older")]), ("others", "awaiting review"))
        self.assertEqual(move(reviews=[review("them", "COMMENTED"), review("other", "APPROVED")]), ("you", "approved"))

    def test_my_own_replies_on_my_pr_are_no_comment_to_address(self):
        self.assertEqual(move(reviews=[review(ME, "COMMENTED")]), ("others", "awaiting review"))

    def test_only_each_persons_last_review_counts(self):
        self.assertEqual(move(reviews=[review("them", "CHANGES_REQUESTED"), review("them", "APPROVED")]), ("you", "approved"))

    def test_a_later_comment_doesnt_clear_a_block_or_an_approval(self):
        self.assertEqual(move(reviews=[review("them", "CHANGES_REQUESTED"), review("them", "COMMENTED")]), ("you", "changes requested"))
        self.assertEqual(move(reviews=[review("them", "APPROVED"), review("them", "COMMENTED")]), ("you", "approved"))

    def test_bots_and_dismissed_reviews_dont_count(self):
        self.assertEqual(move(reviews=[review("copilot", "CHANGES_REQUESTED", kind="Bot"), review("them", "DISMISSED")]), ("others", "awaiting review"))


class TheirPRs(unittest.TestCase):
    def test_asked_to_review(self):
        self.assertEqual(move("them", requested=True), ("you", "needs review"))
        self.assertEqual(move("them", reviews=[review(ME, "COMMENTED", "older")], requested=True), ("you", "re-review"))

    def test_a_draft_waits_even_when_requested(self):
        self.assertEqual(move("them", draft=True, requested=True), ("others", "draft"))

    def test_a_dismissed_approval_asked_again_is_a_re_review(self):
        self.assertEqual(move("them", reviews=[review(ME, "DISMISSED", "older")], requested=True), ("you", "re-review"))

    def test_after_my_review_it_waits_on_them(self):
        self.assertEqual(move("them", reviews=[review(ME, "CHANGES_REQUESTED")]), ("others", "waiting for fixes"))
        self.assertEqual(move("them", reviews=[review(ME, "CHANGES_REQUESTED", "older")]), ("others", "new commits"))
        self.assertEqual(move("them", reviews=[review(ME, "APPROVED", "older")]), ("others", "you approved"))

    def test_a_force_push_that_lost_my_commit_is_new_commits(self):
        self.assertEqual(move("them", reviews=[review(ME, "COMMENTED", None)]), ("others", "new commits"))

    def test_shows_who_got_there_first(self):
        found = classify(pr("them", reviews=[review("other", "APPROVED"), review("them", "COMMENTED")]), ME, True)
        self.assertEqual(found["beaten"], ["other"])


def github(asks=(), below=(), trunk="main"):
    """Stands in for Tools: asks names the branches whose rules want a review, below the PRs with a layer under them."""
    def review_asked(url, branch):
        if isinstance(asks, Exception):
            raise asks
        return branch in asks

    return mock.Mock(**{"review_asked.side_effect": review_asked, "open_below.side_effect": lambda url: [{}] if url in below else [], "stack_base.return_value": trunk})


class ReadyToMerge(unittest.TestCase):
    def listed(self, tools, *args, **fields):
        (found,) = ready_to_merge([classify(pr(*args, **fields), ME)], tools)
        return found["move"], found["state"]

    def test_your_green_pr_that_nobody_has_to_review_is_yours_to_merge(self):
        self.assertEqual(self.listed(github()), ("you", "ready to merge"))

    def test_it_stays_with_people_where_an_approval_is_asked_for(self):
        self.assertEqual(self.listed(github(asks=["main"])), ("others", "awaiting review"))
        tools = github()
        self.assertEqual(self.listed(tools, decision="REVIEW_REQUIRED"), ("others", "awaiting review"))
        tools.review_asked.assert_not_called()

    def test_github_is_asked_only_about_a_pr_that_passes_every_other_test(self):
        for fields in ({"waiting": ["them"]}, {"waiting": ["a team"]}, {"checks": "PENDING"}, {"checks": ""}, {"checks": "FAILURE"}, {"draft": True}, {"author": "them"}, {"threads": [False]}):
            with self.subTest(fields=fields):
                tools = github()
                self.assertNotEqual(self.listed(tools, **fields)[1], "ready to merge")
                self.assertEqual(tools.mock_calls, [])

    def test_a_failed_read_leaves_it_with_people_and_the_rest_of_the_list_loads(self):
        tools = github()
        tools.review_asked.side_effect = [ToolError("HTTP 403"), False]
        found = ready_to_merge([classify(pr(url="a"), ME), classify(pr(url="b"), ME)], tools)
        self.assertEqual([p["state"] for p in found], ["awaiting review", "ready to merge"])

    def test_a_layer_of_a_stack_is_judged_by_the_branch_under_the_stack(self):
        self.assertEqual(self.listed(github(asks=["main"], below=["u"]), base="lower"), ("others", "awaiting review"))
        self.assertEqual(self.listed(github(asks=["lower"], below=["u"]), base="lower"), ("you", "ready to merge"))

    def test_nothing_is_ready_where_its_base_asks_for_an_approval_and_the_rest_stay_as_they_were(self):
        made = random.Random(1221)
        for case in range(500):
            asks = made.choice([["main"], ["lower"], ["main", "lower"], [], ToolError("HTTP 502")])
            stacked, own = made.random() < 0.3, made.choice(["main", "lower"])
            judged = "main" if stacked else own
            reviews = [review("them", made.choice(["APPROVED", "COMMENTED", "CHANGES_REQUESTED"]), made.choice(["head", "old"]))] if made.random() < 0.3 else []
            before = classify(pr(made.choice([ME, "them"]), reviews, made.random() < 0.2, made.choice(["SUCCESS", "PENDING", ""]), made.choice([(), ["them"]]), decision=made.choice([None, "REVIEW_REQUIRED"]), base=own), ME)
            (after,) = ready_to_merge([dict(before)], github(asks, ["u"] if stacked else []))
            with self.subTest(case=case):
                if after["state"] == "ready to merge":
                    self.assertNotIsInstance(asks, Exception)
                    self.assertNotIn(judged, asks)
                    self.assertEqual((before["state"], before["decision"]), ("awaiting review", ""))
                else:
                    self.assertEqual(after, before)


class Fetch(unittest.TestCase):
    def data(self, **lists):
        empty = {"nodes": []}
        return {"data": {"viewer": {"login": ME}, "mine": empty, "requested": empty, "reviewed": empty, "merged_mine": empty, "merged_reviewed": empty, **{k: {"nodes": v} for k, v in lists.items()}}}

    def test_each_query_asks_for_the_review_decision_and_the_base(self):
        with mock.patch("workshop.prs.run_json", return_value=self.data()) as call:
            fetch("", 0.0)
        for sent in call.call_args_list:
            self.assertRegex(sent.args[-1], r"\breviewDecision\b")
            self.assertRegex(sent.args[-1], r"\bbaseRefName\b")

    def test_each_list_is_its_own_query(self):
        reply = self.data()
        reply["data"]["asked0"] = None
        with mock.patch("workshop.prs.run_json", return_value=reply) as call:
            fetch("", 0.0, {"u": 1.0})
        self.assertEqual(sorted(c.args[-1].count("search(") for c in call.call_args_list), [0, 1, 1, 1, 1, 1])

    def test_a_poll_costs_less_than_half_of_the_45_points_it_did(self):
        sent = []

        def reply(*argv):
            sent.append(argv[-1].removeprefix("query="))
            if "nodes(ids:" in sent[-1]:
                ids = json.loads(re.search(r"nodes\(ids: (\[.*?\])\)", sent[-1])[1])
                return {"data": {"nodes": [{"id": i, "comments": {"nodes": [{"body": i, "author": None}]}} for i in ids]}}
            name = re.search(r"(\w+): search", sent[-1])[1]
            threads = [[{"id": f"{name}-{n}-{t}", "isResolved": False, "path": "a", "line": 1} for t in range(30)] for n in range(25)]  # as full as the queries allow
            return {"data": {"viewer": {"login": ME}, name: {"nodes": [pr(url=f"{name}-{n}") | {"reviewThreads": {"nodes": of}} for n, of in enumerate(threads)]}}}

        with mock.patch("workshop.prs.run_json", side_effect=reply):
            found = {p["url"]: p for p in fetch("", 0.0)}
        self.assertEqual(found["mine-3"]["discussion"][9]["said"], [{"who": "ghost", "text": "mine-3-9"}])
        self.assertEqual(found["merged_mine-3"]["discussion"][9]["said"], [])  # merged PRs go without first
        self.assertLess(sum(map(price, sent)), 45 / 2)

    def test_a_pr_found_twice_shows_once_and_keeps_the_request(self):
        same = pr("them", reviews=[review(ME, "COMMENTED", "older")])
        with mock.patch("workshop.prs.run_json", return_value=self.data(requested=[same], reviewed=[same])):
            found = fetch("", 0.0)
        self.assertEqual([(p["move"], p["state"]) for p in found], [("you", "re-review")])

    def test_a_pr_asked_about_in_chat_shows_as_yours_to_review(self):
        asked = pr("them") | {"state": "OPEN"}
        reply = self.data()
        reply["data"]["asked0"] = asked
        with mock.patch("workshop.prs.run_json", return_value=reply) as call:
            found = fetch("", 0.0, {asked["url"]: 1.0})
        self.assertTrue(any("resource(url:" in sent.args[-1] for sent in call.call_args_list))
        self.assertEqual([(p["move"], p["state"], p["chat"]) for p in found], [("you", "needs review", True)])

    def test_chat_only_means_a_github_request_isnt_yours(self):
        with mock.patch("workshop.prs.run_json", return_value=self.data(requested=[pr("them")])):
            self.assertEqual([(p["move"], p["state"]) for p in fetch("", 0.0, {}, True)], [("others", "open")])

    def chat_after(self, asked_at):
        asked = pr("them", reviews=[review(ME, "APPROVED")]) | {"state": "OPEN"}
        reply = self.data()
        reply["data"]["asked0"] = asked
        with mock.patch("workshop.prs.run_json", return_value=reply):
            return [(p["move"], p["state"]) for p in fetch("", 0.0, {asked["url"]: asked_at})]

    def test_your_review_answers_the_ask_in_chat(self):
        self.assertEqual(self.chat_after(datetime(2026, 10, 30, tzinfo=UTC).timestamp()), [("others", "you approved")])

    def test_a_newer_ask_in_chat_comes_back_to_you(self):
        self.assertEqual(self.chat_after(datetime(2026, 11, 1, tzinfo=UTC).timestamp()), [("you", "re-review")])

    def chat_reviewed_by_them(self, state, asked_at):
        asked = pr("them", reviews=[review("other", state)]) | {"state": "OPEN"}
        reply = self.data()
        reply["data"]["asked0"] = asked
        with mock.patch("workshop.prs.run_json", return_value=reply):
            return [(p["move"], p["state"], p["beaten"]) for p in fetch("", 0.0, {asked["url"]: asked_at})]

    def test_someone_elses_approval_answers_the_ask_in_chat(self):
        self.assertEqual(self.chat_reviewed_by_them("APPROVED", datetime(2026, 10, 30, tzinfo=UTC).timestamp()), [("others", "open", [])])

    def test_someone_elses_comment_leaves_the_ask_with_you(self):
        self.assertEqual(self.chat_reviewed_by_them("COMMENTED", datetime(2026, 10, 30, tzinfo=UTC).timestamp()), [("you", "needs review", ["other"])])

    def test_an_approval_before_the_ask_leaves_it_with_you(self):
        self.assertEqual(self.chat_reviewed_by_them("APPROVED", datetime(2026, 11, 1, tzinfo=UTC).timestamp()), [("you", "needs review", ["other"])])

    def test_a_chat_pr_thats_closed_or_gone_doesnt_show(self):
        reply = self.data()
        reply["data"]["asked0"], reply["data"]["asked1"] = pr("them") | {"state": "MERGED"}, None
        with mock.patch("workshop.prs.run_json", return_value=reply):
            self.assertEqual(fetch("", 0.0, {"a": 1.0, "b": 1.0}), [])

    def test_merged_ones_are_done(self):
        with mock.patch("workshop.prs.run_json", return_value=self.data(merged_mine=[pr()])):
            self.assertEqual(fetch("", 0.0)[0]["move"], "done")

    def test_scope_reaches_every_search(self):
        self.assertTrue(all("org:x" in query for query, size in searches("org:x", 0.0).values()))
        self.assertIn("merged:>=1969-12-25", searches("", 0.0)["merged_mine"][0])


if __name__ == "__main__":
    unittest.main()
