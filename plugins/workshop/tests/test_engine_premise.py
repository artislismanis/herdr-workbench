import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import lead  # noqa: E402
from workshop.engine_premise import _premise_of  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.sources import Comment  # noqa: E402
from fakes import Case, OnAPr, to_draft  # noqa: E402

DIAGNOSE = "Don't try a third fix yet"
FIX_CI = "CI is failing on"
LEAD = "The lead agent, from the standing decisions,"


class RedThreeTimes(OnAPr):
    """The shipped fix-ci pipeline: its first round is a fix, and a red CI sends it back."""

    writes_notes = True

    def setUp(self):
        super().setUp()
        self.tools.ci, self.tools.tree = self.RED, "same"

    def start(self):
        return self.engine.start("r", "ci-7", self.root, "main", load("fix-ci"), self.source, pr=self.URL, fixing=True)

    def files(self, run):
        return self.engine.store.files(run)

    def fix(self, run, premise=None):
        """The agent fixes it on a premise, and CI is still red."""
        if premise:
            (self.files(run) / "premise.md").write_text(f"PREMISE: {premise}\n")
        (self.files(run) / "fix-ci.md").write_text("Fixed.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        return self.later(self.engine.advance(run))

    def gated(self, first="a stale cache", second="a stale cache, again", *replies):
        self.tools.replies = ["SAME | both blame the cache", *replies]
        return self.fix(self.fix(self.start(), first), second)

    def diagnose(self, run, text="PREMISE: the clock is wrong\n\n## Diagnostic\n\n$ date\nThu 1 Jan 1970\n", status="idle"):
        (self.files(run) / "premise.md").write_text(text)
        self.tools.statuses[run.agent] = status
        return self.engine.advance(run)

    def sent(self):
        return self.tools.prompts[-1][1]

    def events(self, run, kind):
        return [e for e in self.engine.store.events(run) if e["type"] == kind]

    def test_two_failures_on_one_premise_ask_only_for_a_diagnostic(self):
        run = self.gated()
        self.assertIn(DIAGNOSE, self.sent())
        self.assertIn("1. a stale cache\n2. a stale cache, again\n", self.sent())
        self.assertNotIn(FIX_CI, self.sent())
        judge = self.tools.asked[0]
        self.assertEqual((len(self.tools.asked), judge["model"], judge["tools"], judge["user_settings_only"]), (1, "sonnet", [], True))
        self.assertIn("First premise: a stale cache\n", judge["prompt"])
        self.assertEqual(judge["tags"], {"repo": run.repo, "ticket": run.key, "step": "fix-ci"})
        self.assertEqual([e["same"] for e in self.events(run, "premise_compared")], [True])
        self.assertTrue(all(e["check"] for e in self.events(run, "spent") if "check" in e))
        self.assertEqual(sorted(p.name for p in self.files(run).glob("premise-*.md")), ["premise-fix-ci-1.md", "premise-fix-ci-2.md"])

    def test_every_fix_is_told_to_state_its_premise(self):
        run = self.start()
        self.assertIn(f"write `{self.files(run)}/premise.md` with one line, `PREMISE:", self.sent())

    def test_a_blank_premise_counts_as_a_match_with_no_call(self):
        self.fix(self.fix(self.start()), "a stale cache")
        self.assertIn(DIAGNOSE, self.sent())
        self.assertIn("1. (none given)", self.sent())
        self.assertEqual(self.tools.asked, [])

    def test_differing_premises_get_the_usual_fix_prompt(self):
        self.tools.replies = ["DIFFERENT | a cache and a clock"]
        run = self.fix(self.fix(self.start(), "a stale cache"), "the clock is wrong")
        self.assertIn(FIX_CI, self.sent())
        self.assertEqual(run.diagnosis, {})

    def test_an_unclear_or_failed_comparison_counts_as_a_match(self):
        for reply in ("Probably different.", ToolError("no answer")):
            with self.subTest(reply=reply):
                self.setUp()
                self.tools.replies = [reply]
                self.fix(self.fix(self.start(), "a stale cache"), "the clock is wrong")
                self.assertIn(DIAGNOSE, self.sent())

    def test_a_supported_premise_sends_the_same_agent_on_in_the_same_round(self):
        run = self.gated("a stale cache", "a stale cache", "SUPPORTED | the date is wrong")
        rounds, told = dict(run.loops), len(self.tools.prompts)
        run = self.diagnose(run)
        agent, text = self.tools.prompts[-1]
        self.assertEqual((agent, len(self.tools.prompts), run.current["id"], run.phase, run.loops), (run.agent, told + 1, "fix-ci", "prompted", rounds))
        held = self.files(run) / "held-fix-ci.md"
        self.assertIn(f"following `{held}`", text)
        self.assertIn(FIX_CI, held.read_text())
        self.assertIn("VERDICT: RERUN", held.read_text())
        judge = self.tools.asked[-1]["prompt"]
        self.assertIn("New premise: the clock is wrong", judge)
        self.assertIn("Thu 1 Jan 1970", judge)
        self.assertEqual(self.engine.advance(run).current["id"], "fix-ci")  # no report yet, so the round goes on
        self.tools.statuses[run.agent] = "idle"
        (self.files(run) / "fix-ci.md").write_text("Fixed.\n\nVERDICT: FIXED\n")
        run = self.engine.advance(run)
        self.assertEqual((run.current["id"], run.phase, run.premises["fix-ci"][-1]["premise"]), ("ci", "pushed", "the clock is wrong"))
        run = self.later(run)
        self.assertIn("ci still says FAILED after 2 rounds", run.reason)

    def test_a_loop_gets_one_diagnostic(self):
        run = self.gated("a stale cache", "a stale cache", "SUPPORTED | yes")
        run = self.fix(self.diagnose(run))
        self.assertEqual(run.status, "parked")
        run = self.later(self.engine.retry(run))
        self.assertEqual((run.current["id"], len(run.premises["fix-ci"])), ("fix-ci", 3))
        self.assertIn(FIX_CI, self.sent())
        self.assertNotIn(DIAGNOSE, self.sent())

    def stops(self, why, reply="SUPPORTED | yes", **diagnosis):
        run = self.gated("a stale cache", "a flaky cache", reply)
        run = self.diagnose(run, **diagnosis)
        report = (self.files(run) / "fix-ci.md").read_text()
        self.assertEqual(run.status, "parked")
        self.assertIn("failed twice on one premise", run.reason)
        self.assertIn("## Needs you", report)
        self.assertIn("1. a stale cache\n2. a flaky cache\n", report)
        self.assertIn(why, report)
        self.assertNotIn("holds", self.sent())
        self.assertEqual((lead.stopped(run), [e["supported"] for e in self.events(run, "premise_checked")]), ("", [False]))
        return run

    def test_an_unsupported_premise_stops_for_you_with_the_output(self):
        run = self.stops("it only shows the date", "UNSUPPORTED | it only shows the date")
        self.assertIn("Thu 1 Jan 1970", (self.files(run) / "fix-ci.md").read_text())

    def test_an_unclear_reply_stops_for_you(self):
        self.stops("no clear answer", "I think so")

    def test_a_failed_call_stops_for_you(self):
        self.stops("The judge's call failed", ToolError("no answer"))

    def test_no_diagnostic_stops_for_you(self):
        self.stops("no `## Diagnostic`", text="PREMISE: the clock is wrong\n")

    def test_no_premise_stops_for_you(self):
        self.stops("no new `PREMISE:`", text="## Diagnostic\n\n$ date\nThu 1 Jan 1970\n")

    def test_files_changed_before_the_check_stop_for_you(self):
        run = self.gated("a stale cache", "a flaky cache", "SUPPORTED | yes")
        self.tools.tree = "edited"
        run = self.diagnose(run)
        self.assertIn("It changed files", (self.files(run) / "fix-ci.md").read_text())
        self.assertEqual((run.status, len(self.tools.asked)), ("parked", 1))

    def test_a_long_output_is_cut_in_the_report_from_the_middle(self):
        run = self.stops("no", "UNSUPPORTED | no", text=f"PREMISE: x\n\n## Diagnostic\n\n$ make test\n{'.' * 9000}\nAssertionError\n")
        report = (self.files(run) / "fix-ci.md").read_text()
        self.assertLess(len(report), 5000)
        self.assertIn("$ make test", report)
        self.assertIn("AssertionError", report)

    def test_running_it_again_after_the_stop_is_still_only_the_diagnostic(self):
        run = self.stops("no", "UNSUPPORTED | no")
        self.engine.retry(run)
        self.assertIn(DIAGNOSE, self.sent())

    def test_a_note_after_the_stop_gets_the_fix_prompt(self):
        run = self.stops("no", "UNSUPPORTED | no")
        run = self.engine.retry(run, "Look at the lock")
        self.assertIn(FIX_CI, self.sent())
        self.assertEqual((run.premises, run.diagnosis), ({}, {}))

    def test_passing_a_stopped_diagnostic_by_hand_leaves_nothing_waiting_on_it(self):
        run = self.stops("no", "UNSUPPORTED | no")
        self.assertEqual(self.engine.accept(run).diagnosis, {})

    def test_a_rules_retry_sends_the_diagnostic_again(self):
        run = self.gated()
        self.tools.statuses[run.agent] = "gone"
        run = self.engine.advance(run)
        self.assertEqual((run.status, len(self.events(run, "rule_retried")), len(self.tools.asked)), ("running", 1, 1))
        self.assertEqual(sum(DIAGNOSE in text for _, text in self.tools.prompts), 2)

    def test_a_diagnostic_round_ends_on_its_premise_where_herdr_cant_tell(self):
        run = self.gated("a stale cache", "a stale cache", "SUPPORTED | yes")
        self.diagnose(run, status="unknown")
        self.assertIn("holds", self.sent())

    def test_a_diagnostic_round_ends_on_its_premise_with_a_background_task_left_open(self):
        run = self.gated("a stale cache", "a stale cache", "SUPPORTED | yes")
        self.tools.pending = {"bash-1"}
        self.diagnose(run)
        self.assertIn("holds", self.sent())

    def asked(self, who="A person"):
        """A question answered in the second fix round, after one failed premise is on record."""
        run = self.fix(self.start(), "a stale cache")
        (self.files(run) / "ask.md").write_text("Ask: which cache?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n")
        self.tools.statuses[run.agent] = "idle"
        run = self.engine.advance(run)
        return self.engine.answer(run, "The build one", who=who, person=who == "A person")

    def test_your_answer_starts_the_loop_again_and_the_lead_agents_doesnt(self):
        self.assertEqual(self.asked().premises, {})
        self.setUp()
        self.assertEqual(len(self.asked(LEAD).premises["fix-ci"]), 1)

    def test_your_answer_to_a_diagnostics_question_sends_the_fix_prompt(self):
        run = self.gated()
        (self.files(run) / "ask.md").write_text("Ask: which clock?\nWhy now: It matters.\nOption 1: Yes. Fine.\nRecommendation: 1, as it is fine.\n")
        self.tools.statuses[run.agent] = "idle"
        self.engine.answer(self.engine.advance(run), "The server's")
        self.assertIn(FIX_CI, self.sent())
        self.assertNotIn(DIAGNOSE, self.sent())


class Loops(Case):
    """The ticket pipeline, where qa and the AI review both send work back to implement."""

    writes_notes = True

    def start(self):
        self.tools.tree = None
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, commands={"qa": "make test"})
        run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        return self.implement(run)

    def implement(self, run, premise=None):
        if premise:
            (self.kept() / "premise.md").write_text(f"PREMISE: {premise}\n")
        return self.finish_agent(run, run.step_agent, "implement")

    def qa(self, run, code=1):
        self.assertEqual((run.current["id"], run.phase), ("qa", "prompted"))
        (self.kept() / "qa.exit").write_text(f"{code}\n")
        return self.engine.advance(run)

    def review(self, run, verdict="CHANGES_NEEDED"):
        return self.finish_agent(run, run.step_agent, "ai-review", f"VERDICT: {verdict}\n")

    def capped(self):
        run = self.implement(self.qa(self.start()), "a stale cache")
        run = self.implement(self.qa(run), "a stale cache")
        run = self.qa(run)
        self.assertIn("qa still says FAILED after 2 rounds", run.reason)  # the cap is as it was
        return run

    def sent(self):
        return self.tools.prompts[-1][1]

    def test_a_bare_retry_after_the_cap_gets_a_diagnostic_first(self):
        self.tools.replies = ["SAME | the cache"]
        run = self.qa(self.engine.retry(self.capped()))
        self.assertIn(DIAGNOSE, self.sent())
        self.assertIn(str(self.kept() / "qa.md"), self.sent())
        self.assertEqual(run.diagnosis, {"implement": "asked"})

    def test_a_diagnostic_whose_agent_went_away_is_asked_again_on_any_retry(self):
        for note, person in (("", True), ("The lead agent: it went away", False)):
            with self.subTest(person=person):
                self.setUp()
                self.tools.replies = ["SAME | the cache"]
                run = self.park_gone(self.qa(self.engine.retry(self.capped())))
                run = self.engine.retry(run, note, person=person)
                self.assertIn(DIAGNOSE, self.sent())
                self.assertNotIn("checks failed", self.sent())

    def test_your_note_after_its_agent_went_away_gets_the_fix_prompt(self):
        self.tools.replies = ["SAME | the cache"]
        run = self.park_gone(self.qa(self.engine.retry(self.capped())))
        self.engine.retry(run, "Look at the lock")
        self.assertIn("checks failed", self.sent())
        self.assertNotIn(DIAGNOSE, self.sent())

    def test_a_retry_with_a_note_or_your_comment_doesnt(self):
        def noted(run):
            return self.engine.retry(run, "Look at the lock")

        def commented(run):
            self.source.said = [Comment(run.blocked_at + 1, True, "me", "/ai retry Look at the lock")]
            return self.engine.unblock(run)

        for guide in (noted, commented):
            with self.subTest(guide.__name__):
                self.setUp()
                run = self.qa(guide(self.capped()))
                self.assertIn("checks failed", self.sent())
                self.assertEqual((run.premises, run.diagnosis), ({}, {}))

    def test_the_lead_agents_retry_keeps_the_history(self):
        self.tools.replies = ["SAME | the cache"]
        self.qa(self.engine.retry(self.capped(), "The lead agent: flaky", person=False))
        self.assertIn(DIAGNOSE, self.sent())

    def test_a_fix_its_check_later_passed_isnt_counted(self):
        run = self.implement(self.qa(self.start()), "a stale cache")
        run = self.qa(run, 0)
        for premise in ("a missing test", "a missing test"):
            run = self.qa(self.implement(self.review(run), premise), 0)
            self.assertNotIn(DIAGNOSE, self.sent())
        self.assertEqual([a["sender"] for a in run.premises["implement"]], ["ai-review", "ai-review"])
        self.assertEqual(self.tools.asked, [])

    def test_a_review_that_passes_clears_what_it_sent_back(self):
        run = self.qa(self.start(), 0)
        run = self.qa(self.implement(self.review(run), "a missing test"), 0)
        self.assertEqual(self.review(run, "PASS").premises, {"implement": []})

    def test_a_rejection_at_a_gate_isnt_a_fix_and_starts_the_loop_again(self):
        pipeline = {"name": "x", "steps": [{"id": "work", "kind": "agent", "prompt": "implement.md"}, {"id": "look", "kind": "gate", "report": "work", "then": {"REJECTED": {"goto": "work", "max": 2, "prompt": "fix.md"}}}]}
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, "ws-fd420d-de-1", "work")
        run.premises = {"work": [{"sender": "", "premise": "x"}] * 2}
        run = self.engine.reject(run, "Not like that")
        self.assertEqual((run.current["id"], run.premises), ("work", {}))
        self.assertEqual(self.finish_agent(run, "ws-fd420d-de-1", "work").premises, {})

    def test_a_pipeline_without_the_fields_still_loads(self):
        run = self.start()
        self.assertEqual((run.premises, run.diagnosis, run.premise_base), ({}, {}, []))


class Stated(unittest.TestCase):
    def test_the_premise_above_the_diagnostic_wins_over_one_quoted_in_it(self):
        self.assertEqual(_premise_of("PREMISE: mine\n\n## Diagnostic\n\nPREMISE: quoted\n## a heading in the output\n"), ("mine", "PREMISE: quoted\n## a heading in the output"))
        self.assertEqual(_premise_of("## Diagnostic\nout\nPREMISE: after"), ("after", "out\nPREMISE: after"))
        self.assertEqual(_premise_of("PREMISE:\n"), ("", ""))


if __name__ == "__main__":
    unittest.main()
