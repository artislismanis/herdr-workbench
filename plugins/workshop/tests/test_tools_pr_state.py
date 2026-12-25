import isolation  # noqa: F401
import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from github_fakes import CODEQL, DEPENDABOT, FULL, OFFLINE, OWN, github, job  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.tools import Conflict, Tools  # noqa: E402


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




class Approvals(unittest.TestCase):
    def test_only_peoples_standing_approvals_count(self):
        reviews = [{"state": state, "createdAt": "", "commit": None, "author": {"login": who, "__typename": kind}} for who, state, kind in (("ana", "APPROVED", "User"), ("ana", "COMMENTED", "User"), ("bo", "DISMISSED", "User"), ("robot", "APPROVED", "Bot"), ("me", "APPROVED", "User"))]
        reply = {"data": {"resource": {"author": {"login": "me"}, "reviews": {"nodes": reviews}}}}
        with mock.patch("workshop.tools.run_json", return_value=reply):
            self.assertEqual(Tools().approvers("u"), ["ana"])

    def test_a_link_github_has_no_pr_for_is_an_error(self):
        with mock.patch("workshop.tools.run_json", return_value={"data": {"resource": None}}), self.assertRaises(ToolError):
            Tools().approvers("u")

    def test_asking_again_adds_the_others_to_those_who_asked_for_changes(self):
        reply = {"latestReviews": [{"author": {"login": "ana"}, "state": "CHANGES_REQUESTED"}, {"author": {"login": "bo"}, "state": "COMMENTED"}]}
        with mock.patch("workshop.tools.run_json", return_value=reply), mock.patch("workshop.tools.run") as run:
            Tools().rerequest(Path("."), "7", ["cy", "ana"])
        self.assertEqual(run.call_args.args[-1], "ana,cy")


class FindPr(unittest.TestCase):
    OWN = {"url": "https://github.com/o/r/pull/9", "isCrossRepository": False}
    FORK = {"url": "https://github.com/o/r/pull/66", "isCrossRepository": True}

    def found(self, *prs):
        """What `find_pr` makes of these open PRs. As gh does, it gets the fields it asks for, and 30 PRs unless it asks for more."""
        def listed(*args, cwd):
            asked = dict(zip(args[3::2], args[4::2]))
            return [{field: pr[field] for field in asked["--json"].split(",")} for pr in prs[: int(asked.get("--limit", 30))]]

        with mock.patch("workshop.tools.run_json", side_effect=listed):
            return Tools().find_pr(Path("."), "workshop/de-1")

    def test_a_pr_from_a_fork_never_passes_for_the_pr_of_the_branch(self):
        for name, prs, url in (("fork first", [self.FORK, self.OWN], self.OWN["url"]), ("own first", [self.OWN, self.FORK], self.OWN["url"]), ("fork alone", [self.FORK], ""), ("none", [], "")):
            with self.subTest(name):
                self.assertEqual(self.found(*prs), url)

    def test_many_prs_from_forks_dont_push_the_real_one_off_the_list(self):
        self.assertEqual(self.found(*[self.FORK] * 40, self.OWN), self.OWN["url"])


class HeadBranch(unittest.TestCase):
    def test_it_is_the_branch_of_the_pr_and_nothing_for_a_fork(self):
        for fork, branch in ((False, "workshop/de-1"), (True, "")):
            with self.subTest(fork=fork), mock.patch("workshop.tools.run_json", return_value={"headRefName": "workshop/de-1", "isCrossRepository": fork}):
                self.assertEqual(Tools().head_branch("https://github.com/o/r/pull/9"), branch)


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

    def test_each_azure_build_is_retried_once(self):
        build = "https://dev.azure.com/org/proj/_build/results?buildId="
        with mock.patch("workshop.tools.run") as called:
            Tools().rerun_checks(Path("/w"), [build + "9", build + "9&view=logs&jobId=x", self.RUN + "5"])
        self.assertEqual(called.call_args_list, [
            mock.call("gh", "run", "rerun", "5", "--failed", cwd=Path("/w")),
            mock.call("az", "devops", "invoke", "--org", "https://dev.azure.com/org", "--area", "build", "--resource", "builds", "--route-parameters", "project=proj", "buildId=9", "--http-method", "PATCH", "--query-parameters", "retry=true", "--api-version", "7.1", "-o", "none", cwd=Path("/w")),
        ])

    def test_the_commit_of_a_run_is_read_only_in_the_repo_of_the_pr(self):
        pr = "https://github.com/o/r/pull/7"
        with mock.patch("workshop.tools.run_json", return_value={"headSha": "abc"}) as called:
            self.assertEqual(Tools().run_head(pr, self.RUN + "5/job/6"), "abc")
            for link in ("https://ci.example/actions/runs/5", "https://github.com/o/other/actions/runs/5", "https://ci.example/?u=" + self.RUN + "5"):
                self.assertEqual(Tools().run_head(pr, link), "")
        called.assert_called_once_with("gh", "run", "view", "5", "--repo", "github.com/o/r", "--json", "headSha")

    def test_a_check_from_elsewhere_reruns_nothing(self):
        for link in ("https://ci.test/1", ""):
            with mock.patch("workshop.tools.run") as called, self.assertRaises(ToolError):
                Tools().rerun_checks(Path("/w"), [self.RUN + "5/job/6", link])
            called.assert_not_called()


class FollowPr(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.git("init", "-q", "--bare", "-b", "main", "origin", at=self.root)
        self.git("clone", "-q", "origin", "work", at=self.root)
        self.made = [self.commit(message) for message in ("first", "second", "third")]
        self.git("push", "-q", "origin", "HEAD:main", "HEAD:topic")

    def git(self, *args, at=None):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=at or self.root / "work", check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, message, at=None):
        self.git("commit", "-q", "--allow-empty", "-m", message, at=at)
        return self.git("rev-parse", "HEAD", at=at)

    def pushed_from_elsewhere(self):
        """A commit on origin's `topic` that the clone doesn't have yet."""
        other = self.root / "other"
        self.git("clone", "-q", "-b", "topic", "origin", "other", at=self.root)
        new = self.commit("fourth", at=other)
        self.git("push", "-q", "origin", "HEAD:refs/heads/topic", at=other)
        return new

    def follow(self, to=""):
        Tools().follow_pr(self.root / "work", "topic", "main", to)
        return self.git("rev-parse", "HEAD")

    def test_it_stops_at_the_commit_asked_for_though_the_branch_has_moved_past_it(self):
        self.git("reset", "-q", "--keep", self.made[0])
        self.assertEqual(self.follow(self.made[1]), self.made[1])

    def test_a_tag_on_origin_named_like_the_branch_doesnt_hide_the_new_commits(self):
        for asked in (False, True):
            with self.subTest(asked=asked):
                self.setUp()
                self.git("push", "-q", "origin", f"{self.made[0]}:refs/tags/topic")
                new = self.pushed_from_elsewhere()
                self.assertEqual(self.follow(new if asked else ""), new)

    def test_a_tag_in_the_clone_named_like_the_branch_on_origin_isnt_followed(self):
        self.git("tag", "origin/topic", self.made[0])
        new = self.pushed_from_elsewhere()
        self.assertEqual(self.follow(), new)

    def test_a_branch_that_was_force_pushed_is_still_followed(self):
        self.git("push", "-q", "origin", f"+{self.made[0]}:refs/heads/topic")
        self.assertEqual(self.follow(), self.made[0])


class MergeIn(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.test")
        self.start = self.commit("a.txt", "one")
        self.git("checkout", "-q", "-b", "theirs")
        self.theirs = self.commit("a.txt", "theirs")
        self.git("checkout", "-q", "main")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.work, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, text):
        (self.work / name).write_text(text)
        self.git("add", name)
        self.git("commit", "-q", "-m", text)
        return self.git("rev-parse", "HEAD")

    def test_undo_leaves_out_the_merge_of_what_was_pushed_already(self):
        fix = self.commit("b.txt", "fix")
        Tools().merge_in(self.work, self.theirs)
        self.assertEqual((self.work / "a.txt").read_text(), "theirs")
        self.assertEqual(Tools().undo(self.work, self.theirs), [f"git revert {fix[:12]}"])

    def test_a_conflict_leaves_the_checkout_as_it_was(self):
        fix = self.commit("a.txt", "fix")
        with self.assertRaisesRegex(Conflict, "a.txt"):
            Tools().merge_in(self.work, self.theirs)
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("status", "--porcelain"), Tools().merging(self.work)), (fix, "", False))

    def test_the_files_that_clash_are_named_and_the_checkout_is_not_touched(self):
        self.git("checkout", "-q", "theirs")
        gone = self.commit("gone.txt", "base")
        self.git("checkout", "-q", "main")
        self.git("reset", "-q", "--hard", gone)
        self.git("checkout", "-q", "theirs")
        self.git("rm", "-q", "gone.txt")
        self.git("commit", "-q", "-m", "deleted")
        theirs = self.commit("a.txt", "theirs again")
        self.git("checkout", "-q", "main")
        self.commit("gone.txt", "edited")
        head = self.commit("a.txt", "mine")
        self.assertEqual(sorted(Tools().clashing(self.work, theirs)), ["a.txt", "gone.txt"])
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("status", "--porcelain")), (head, ""))
        self.assertEqual(Tools().clashing(self.work, self.start), [])

    def test_a_merge_already_in_progress_is_left_alone(self):
        self.commit("a.txt", "fix")
        subprocess.run(["git", "merge", "theirs"], cwd=self.work, capture_output=True)
        with self.assertRaisesRegex(Conflict, "already in progress"):
            Tools().merge_in(self.work, self.theirs)
        self.assertTrue(Tools().merging(self.work))


class DependabotJobs(unittest.TestCase):
    """A commit's checks leave out the failed update jobs of Dependabot, told by the path of their run."""

    def read(self, checks, runs, ref="main"):
        self.asked = []
        with github({ref: checks}, runs, self.asked), contextlib.redirect_stderr(io.StringIO()):
            return [(c["name"], c["state"]) for c in Tools().commit_checks("o/r", ref)]

    def test_a_failed_job_is_left_out_and_the_repo_and_codeql_checks_stay(self):
        checks = [job(1), job(2, "test"), job(3, "Analyze")]
        self.assertEqual(self.read(checks, {1: DEPENDABOT, 2: OWN, 3: CODEQL}), [("test", "FAILURE"), ("Analyze", "FAILURE")])

    def test_jobs_of_one_name_are_told_apart_by_run(self):
        checks = [job(1), job(2, conclusion="success"), job(3)]
        self.assertEqual(self.read(checks, {1: DEPENDABOT, 2: DEPENDABOT, 3: OWN}), [("Dependabot", "SUCCESS"), ("Dependabot", "FAILURE")])

    def test_several_failed_jobs_take_one_read_of_the_runs_by_full_commit_id(self):
        self.assertEqual(self.read([job(1), job(2)], {1: DEPENDABOT, 2: DEPENDABOT}), [])
        self.assertEqual([url for url in self.asked if "/actions/runs" in url], [f"repos/o/r/actions/runs?head_sha={FULL}&per_page=100"])

    def test_with_nothing_failed_the_runs_are_not_read(self):
        self.read([job(1, conclusion="success"), job(2, conclusion="cancelled"), job(3, conclusion=None) | {"status": "in_progress"}], {})
        self.assertFalse([url for url in self.asked if "/actions/runs" in url])

    def test_a_job_whose_run_cannot_be_told_still_counts(self):
        for name, check, runs in (("read fails", job(1), OFFLINE), ("bad answer", job(1), ValueError("not JSON")), ("run missing", job(1), {2: DEPENDABOT}), ("no id in the link", job(1, link="https://github.com/o/r/runs/1"), {1: DEPENDABOT})):
            with self.subTest(name):
                self.assertEqual(self.read([check], runs), [("Dependabot", "FAILURE")])

    def test_ignored_checks_names_what_was_left_out(self):
        with github({"main": [job(1), job(2, "test")]}, {1: DEPENDABOT, 2: OWN}):
            self.assertEqual(Tools().ignored_checks("o/r", "main"), {"Dependabot"})

    def test_a_cancelled_update_job_keeps_its_name_among_those_left_out(self):
        with github({"main": [job(1), job(2, conclusion="cancelled")]}, {1: DEPENDABOT, 2: DEPENDABOT}):
            self.assertEqual(Tools().ignored_checks("o/r", "main"), {"Dependabot"})


if __name__ == "__main__":
    unittest.main()
