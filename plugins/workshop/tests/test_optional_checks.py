"""At `ci`, a failed check the base doesn't require is rerun once, and never sends the work back."""
import isolation  # noqa: F401
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.__main__ import watch_prs  # noqa: E402
from workshop.shell import Limited, Offline, ToolError  # noqa: E402
import test_engine_keeping as keeping  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case, to_draft  # noqa: E402

RUN = "https://github.com/o/r/actions/runs/5/job/6"
OTHER_RUN = "https://github.com/o/r/actions/runs/7/job/8"
ELSEWHERE = "https://github.com/o/r/runs/9"  # as CodeQL links its check


def check(name, state="SUCCESS", link=RUN):
    return {"name": name, "state": state, "link": link}


NEEDED = check("test")
RED = check("evals", "FAILURE", OTHER_RUN)


class OptionalChecks(Case):
    writes_notes = True
    at_ci, later = keeping.WorkItemCi.at_ci, keeping.WorkItemCi.later

    def setUp(self):
        super().setUp()
        self.tools.required = ["test"]

    def start(self, commands=None):
        return self.engine.start("repo", "DE-1", self.root, "main", to_draft("ci"), self.source, commands=commands)

    def seen(self, *checks, run=None, seconds=None):
        run = run or self.at_ci()
        self.tools.ci = list(checks)
        return self.later(run) if seconds is None else self.later(run, seconds)

    def report(self, run):
        return self.engine._report(run, run.pipeline["steps"][run.index_of("ci")]).read_text(encoding="utf-8")

    def logged(self, kind, field="reason"):
        return [e[field] for e in self.engine.store.history() if e.get("held_as", e["type"]) == kind]

    def assert_done(self, run, *named):
        self.assertEqual((run.stands, self.report(run).strip().splitlines()[-1]), ("finished", "VERDICT: PASS"))
        handover = self.engine.handover(run)
        said = [line for line in handover.splitlines() if "doesn't require it" in line]
        self.assertEqual(said, [f"- Failed, though main doesn't require it{note}: {name} {link}" for name, link, note in named])
        for line in said:
            self.assertIn(line, self.report(run))
            self.assertIn(line, self.source.reports[-1])

    def assert_sent_back(self, run):
        self.assertEqual((run.current["id"], self.tools.reruns), ("build", []))

    def test_it_is_rerun_and_not_sent_back(self):
        run = self.seen(NEEDED, RED)
        self.assertEqual((run.current["id"], run.phase, self.tools.reruns), ("ci", "pushed", [[OTHER_RUN]]))
        self.assertEqual(self.logged("rule_retried", "rule"), ["optional check"])
        self.assertEqual(self.engine.advance(run).current["id"], "ci")  # the old result is still showing

    def test_the_rerun_waits_for_the_other_checks(self):
        run = self.seen(NEEDED, RED, check("slow", "IN_PROGRESS"))
        self.assertEqual((run.current["id"], self.tools.reruns), ("ci", []))
        self.seen(NEEDED, RED, check("slow"), run=run)
        self.assertEqual(self.tools.reruns, [[OTHER_RUN]])

    def test_a_rerun_that_passes_names_nothing(self):
        run = self.seen(NEEDED, check("evals"), run=self.seen(NEEDED, RED))
        self.assert_done(run)

    def test_a_rerun_that_fails_still_finishes_and_names_it(self):
        run = self.seen(NEEDED, RED, run=self.seen(NEEDED, RED))
        self.assert_done(run, ("evals", OTHER_RUN, ""))
        self.assertEqual(len(self.tools.reruns), 1)

    def test_a_required_one_goes_back_at_once_with_an_optional_one_beside_it(self):
        self.assert_sent_back(self.seen(check("test", "FAILURE"), RED))

    def test_the_fix_is_told_which_red_ones_the_base_doesnt_require(self):
        run = self.seen(check("test", "FAILURE"), RED, check("lint"))
        self.assert_sent_back(run)
        self.assertEqual([line for line in self.report(run).splitlines() if "require" in line], [f"- Failed, though main doesn't require it: evals {OTHER_RUN}"])
        self.assertTrue(self.report(run).endswith("VERDICT: FAILED\n"))
        self.assertEqual(run.left_red, {})  # only a pass leaves one red

    def test_the_fix_is_told_which_required_ones_were_skipped_beside_them(self):
        for state in ("FAILURE", "SUCCESS"):
            with self.subTest(test=state):
                self.setUp()
                self.tools.required = ["test", "build"]
                run = self.seen(check("test", state), check("build", "SKIPPED"), RED, check("docs", "SKIPPED"))
                self.assert_sent_back(run)
                self.assertEqual([line for line in self.report(run).splitlines() if "require" in line], [f"- Failed, though main doesn't require it: evals {OTHER_RUN}", f"- Skipped, though main requires it: build {RUN}"])

    def test_no_red_one_is_named_as_not_required_where_it_may_be(self):
        for why, required, needed in (("nothing required", [], [check("test", "FAILURE")]), ("unread", ToolError("404"), [check("test", "FAILURE")])):
            with self.subTest(why=why):
                self.setUp()
                self.tools.required_checks = mock.Mock(side_effect=[required] * 9)
                run = self.seen(*needed, RED)
                self.assert_sent_back(run)
                self.assertNotIn("doesn't require it", self.report(run))

    def test_a_skipped_required_one_beside_a_red_one_goes_back(self):
        self.assert_sent_back(self.seen(check("test", "SKIPPED"), RED))

    def test_a_skipped_required_one_with_nothing_red_passes(self):
        run = self.seen(check("test", "SKIPPED"), check("evals"))
        self.assert_done(run)

    def test_the_watch_starts_a_fix_where_a_required_one_is_skipped_later(self):
        run = self.seen(NEEDED, RED, run=self.seen(NEEDED, RED))
        self.tools.ci = [check("test", "SKIPPED"), RED]
        self.tools.statuses[run.agent] = "idle"
        cfg = {"repos": {"repo": {"watch": True, "path": str(self.root)}}}
        with cli_patch("begin_fix_ci") as fix, contextlib.redirect_stdout(io.StringIO()):
            watch_prs(self.engine, cfg)
        self.assertEqual(fix.call_count, 1)

    def test_it_waits_while_a_required_check_runs_or_isnt_listed(self):
        for needed in ([check("test", "IN_PROGRESS")], []):
            with self.subTest(needed=needed):
                self.setUp()
                run = self.seen(*needed, RED)
                self.assertEqual((run.stands, run.current["id"], self.tools.reruns), ("working", "ci", []))
                run = self.seen(*needed, RED, run=run, seconds=61 * 60)
                self.assertEqual((run.current["id"], self.tools.reruns), ("ci", []))
                self.assertIn("CI hasn't finished after", self.logged("rule_retried")[-1])  # the stop, which a rule takes as it does today

    def test_a_failed_read_of_the_required_checks_sends_it_back(self):
        self.tools.required_checks = mock.Mock(side_effect=ToolError("404"))
        self.assert_sent_back(self.seen(NEEDED, RED))
        self.assertIn("required checks: 404", self.logged("check_failed"))

    def test_a_base_that_requires_nothing_sends_it_back(self):
        self.tools.required = []
        self.assert_sent_back(self.seen(NEEDED, RED))

    def test_a_dropped_connection_or_the_limit_waits_for_the_read(self):
        for failed in (Offline("no route"), Limited("used up")):
            with self.subTest(failed=failed):
                self.setUp()
                read, self.tools.required_checks = self.tools.required_checks, mock.Mock(side_effect=failed)
                run = self.seen(NEEDED, RED)
                self.assertEqual((run.stands, run.current["id"], self.tools.reruns), ("working", "ci", []))
                self.tools.required_checks = read
                self.engine.advance(run)
                self.assertEqual(self.tools.reruns, [[OTHER_RUN]])

    def test_one_that_cant_be_rerun_is_named_and_the_others_still_are(self):
        scan = check("CodeQL", "FAILURE", ELSEWHERE)
        run = self.seen(NEEDED, RED, scan)
        self.assertEqual(self.tools.reruns, [[OTHER_RUN]])
        run = self.seen(NEEDED, check("evals"), scan, run=run)
        self.assert_done(run, ("CodeQL", ELSEWHERE, " (not rerun)"))

    def test_a_refused_rerun_holds_back_no_other(self):
        asked = []

        def rerun(work, links):
            asked.append(links)
            if links == [OTHER_RUN]:
                raise ToolError("too old")

        self.tools.rerun_checks = rerun
        lint = check("lint", "FAILURE")
        run = self.seen(NEEDED, RED, lint)
        self.assertEqual((run.current["id"], asked), ("ci", [[OTHER_RUN], [RUN]]))
        run = self.seen(NEEDED, RED, check("lint"), run=run)
        self.assert_done(run, ("evals", OTHER_RUN, " (not rerun: too old)"))

    def test_a_refusal_on_an_earlier_look_is_still_named_at_the_time_limit(self):
        def rerun(work, links):
            if links == [OTHER_RUN]:
                raise ToolError("too\nold")

        self.tools.rerun_checks = rerun
        going = check("lint", "IN_PROGRESS")
        run = self.seen(NEEDED, RED, check("lint", "FAILURE"))
        run = self.seen(NEEDED, RED, going, run=run, seconds=61 * 60)
        said = f"- Failed, though main doesn't require it (not rerun: too old): evals {OTHER_RUN}"
        self.assertEqual(run.stands, "finished")
        self.assertIn(said, self.report(run))
        self.assertIn(said, self.engine.handover(run))

    def test_at_the_time_limit_it_finishes_without_the_rerun(self):
        run = self.seen(NEEDED, RED, check("slow", "IN_PROGRESS"), seconds=61 * 60)
        self.assert_done(run, ("evals", OTHER_RUN, " (not rerun)"))

    def test_at_the_time_limit_it_finishes_while_the_rerun_is_still_going(self):
        going = check("evals", "IN_PROGRESS", OTHER_RUN)
        run = self.seen(NEEDED, going, run=self.seen(NEEDED, RED))
        self.assertEqual((run.stands, run.current["id"]), ("working", "ci"))
        run = self.seen(NEEDED, going, run=run, seconds=61 * 60)
        said = f"- Still rerunning after a failure, though main doesn't require it: evals {OTHER_RUN}"
        self.assertEqual((run.stands, self.report(run).strip().splitlines()[-1]), ("finished", "VERDICT: PASS"))
        self.assertIn(said, self.report(run))
        self.assertIn(said, self.engine.handover(run))

    def test_a_run_that_isnt_on_this_commit_is_not_rerun(self):
        for found in (mock.Mock(return_value="c" * 40), mock.Mock(return_value=""), mock.Mock(side_effect=ToolError("404"))):
            with self.subTest(found=found):
                self.setUp()
                self.tools.run_head = found
                run = self.seen(NEEDED, RED)
                self.assertEqual(self.tools.reruns, [])
                self.assert_done(run, ("evals", OTHER_RUN, " (not rerun)"))

    def test_a_check_the_flaky_rule_reran_gets_no_second_one(self):
        self.engine.flaky_for = lambda run: ["test", "evals"]
        run = self.seen(check("test", "FAILURE"), RED)
        self.assertEqual(self.tools.reruns, [[RUN, OTHER_RUN]])
        run = self.seen(NEEDED, RED, run=run)
        self.assert_done(run, ("evals", OTHER_RUN, ""))
        self.assertEqual(len(self.tools.reruns), 1)

    def test_a_new_round_reruns_a_new_commit_and_drops_what_passed(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("ci", "copilot"), self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        run = self.seen(NEEDED, RED, run=self.seen(NEEDED, RED, run=run))
        self.assertEqual(run.current["id"], "copilot")
        self.assertIn("evals", self.engine.handover(run))
        self.tools.copilot_reviewed, self.tools.copilot_threads = True, [keeping.WorkItemCopilot.THREAD]
        run = self.engine.advance(run)
        (self.kept() / "copilot-replies.json").write_text('[{"thread": "T1", "reply": "Fixed."}]')
        self.tools.heads[0] = "b" * 40
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-2", "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.current["id"], self.engine.handover(run).count("evals")), ("ci", 0))
        run = self.seen(NEEDED, RED, run=run)
        self.assertEqual(len(self.tools.reruns), 2)
        run = self.seen(NEEDED, check("evals"), run=run)
        self.assertEqual((run.stands, self.engine.handover(run).count("evals")), ("finished", 0))

    def test_the_watch_holds_the_fix_while_the_required_checks_cant_be_read(self):
        run = self.seen(NEEDED, RED, run=self.seen(NEEDED, RED))
        self.tools.ci = [check("test", "FAILURE"), RED]
        self.tools.statuses[run.agent] = "idle"
        cfg = {"repos": {"repo": {"watch": True, "path": str(self.root)}}}
        read, self.tools.required_checks = self.tools.required_checks, mock.Mock(side_effect=ToolError("502"))
        with cli_patch("begin_fix_ci") as fix, contextlib.redirect_stdout(io.StringIO()):
            watch_prs(self.engine, cfg)
            self.assertEqual(fix.call_count, 0)
            self.tools.required_checks = read
            watch_prs(self.engine, cfg)
            self.assertEqual(fix.call_count, 1)

    def test_the_watch_starts_no_fix_on_that_commit(self):
        run = self.seen(NEEDED, RED, run=self.seen(NEEDED, RED))
        self.assert_done(run, ("evals", OTHER_RUN, ""))
        cfg = {"repos": {"repo": {"watch": True, "path": str(self.root)}}}
        self.tools.statuses[run.agent] = "idle"
        with cli_patch("begin_fix_ci") as fix, contextlib.redirect_stdout(io.StringIO()):
            watch_prs(self.engine, cfg)
            self.assertEqual(fix.call_count, 0)
            self.tools.heads[0] = "b" * 40  # someone pushed, and you pulled it
            watch_prs(self.engine, cfg)
            self.assertEqual(fix.call_count, 1)


if __name__ == "__main__":
    unittest.main()
