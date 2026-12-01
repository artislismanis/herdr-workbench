import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import Tools  # noqa: E402


def decision(given: str, *states: str) -> str:
    reply = {"reviewDecision": given, "latestReviews": [{"author": {"login": f"p{n}"}, "state": s} for n, s in enumerate(states)]}
    with mock.patch("workshop.tools.run_json", return_value=reply):
        return Tools().pr_state("u")["reviewDecision"]


class ApprovalWithoutARule(unittest.TestCase):
    def test_github_decision_stands_when_given(self):
        self.assertEqual(decision("REVIEW_REQUIRED", "APPROVED"), "REVIEW_REQUIRED")

    def test_an_approval_counts_where_the_branch_asks_for_no_review(self):
        self.assertEqual(decision("", "COMMENTED", "APPROVED"), "APPROVED")

    def test_a_change_request_holds_it_back(self):
        self.assertEqual(decision("", "APPROVED", "CHANGES_REQUESTED"), "")
        self.assertEqual(decision("", "COMMENTED"), "")




class WarmedReads(unittest.TestCase):
    def test_a_warmed_read_is_used_once_then_read_live(self):
        tools = Tools()
        with mock.patch("workshop.tools.run_json", side_effect=[{"reviewDecision": "APPROVED", "n": 1}, {"reviewDecision": "APPROVED", "n": 2}]) as live:
            tools.warm("pr_state", "u")
            self.assertEqual([tools.pr_state("u")["n"], tools.pr_state("u")["n"]], [1, 2])
        self.assertEqual(live.call_count, 2)


class Timeline(unittest.TestCase):
    def test_every_page_is_read_by_the_prs_own_url_and_a_warmed_read_used_once(self):
        tools = Tools()
        with mock.patch("workshop.tools.run_json", return_value=[[{"event": "a"}], [{"event": "b"}]]) as live:
            tools.warm("timeline", "https://github.com/o/r/pull/9")
            self.assertEqual(tools.timeline("https://github.com/o/r/pull/9"), [{"event": "a"}, {"event": "b"}])
        live.assert_called_once_with("gh", "api", "repos/o/r/issues/9/timeline", "--paginate", "--slurp")


class Health(unittest.TestCase):
    def test_one_read_gives_the_state_the_head_and_every_check(self):
        reply = {"state": "OPEN", "isDraft": False, "mergeable": "CONFLICTING", "headRefOid": "abc", "statusCheckRollup": [{"__typename": "CheckRun", "name": "test", "conclusion": "FAILURE", "detailsUrl": "d"}, {"__typename": "StatusContext", "context": "ci", "state": "PENDING"}]}
        with mock.patch("workshop.tools.run_json", return_value=reply) as live:
            found = Tools().health("u")
        self.assertEqual(live.call_count, 1)
        self.assertEqual((found["state"], found["draft"], found["mergeable"], found["head"]), ("OPEN", False, "CONFLICTING", "abc"))
        self.assertEqual([(c["name"], c["state"]) for c in found["checks"]], [("test", "FAILURE"), ("ci", "PENDING")])

    def test_a_missing_answer_is_unknown(self):
        with mock.patch("workshop.tools.run_json", return_value={"state": "OPEN", "isDraft": True, "headRefOid": "abc", "statusCheckRollup": None}):
            self.assertEqual(Tools().health("u")["mergeable"], "UNKNOWN")


class Rerun(unittest.TestCase):
    RUN = "https://github.com/o/r/actions/runs/"

    def test_each_run_is_rerun_once_by_its_run_not_its_job(self):
        with mock.patch("workshop.tools.run") as called:
            Tools().rerun_checks(Path("/w"), [self.RUN + "5/job/6", self.RUN + "5/job/7", self.RUN + "8"])
        self.assertEqual(called.call_args_list, [mock.call("gh", "run", "rerun", n, "--failed", cwd=Path("/w")) for n in ("5", "8")])

    def test_a_check_from_elsewhere_reruns_nothing(self):
        for link in ("https://ci.test/1", ""):
            with mock.patch("workshop.tools.run") as called, self.assertRaises(ToolError):
                Tools().rerun_checks(Path("/w"), [self.RUN + "5/job/6", link])
            called.assert_not_called()


if __name__ == "__main__":
    unittest.main()
