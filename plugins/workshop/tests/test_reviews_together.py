import isolation  # noqa: F401
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import findings as ledger  # noqa: E402
from workshop import lead, profiles  # noqa: E402
from workshop.engine import Engine  # noqa: E402
from workshop.features import note  # noqa: E402
from workshop.proof import disputed  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from workshop.store import Store  # noqa: E402
from fakes import FakeSource, FakeThrottle, FakeTools  # noqa: E402

SAW = {"ai-review": ["a.py"], "security": ["b.py"]}


class Tools(FakeTools):
    """Each reviewer reviewed its own file, and `fixed` is what each build changes. A tree is named `<build>.<snapshot>`."""

    def __init__(self, root):
        super().__init__(root)
        self.saw, self.fixed, self.build = {}, [], 0

    def snapshot(self, work):
        self.snapshots += 1
        return f"{self.build}.{self.snapshots}"

    def _named(self, *trees):
        if not all(trees):
            raise ToolError("git was handed an empty tree")

    def tree_id(self, work, ref):
        self._named(ref)
        return ref

    def patch(self, work, before, after):
        self._named(before, after)
        return super().patch(work, before, after)

    def touched(self, work, before, after):
        self._named(before, after)
        if before == "abc123":
            return self.saw.get(after, [])
        return [] if before.split(".")[0] == after.split(".")[0] else self.fixed


def report(verdict, finding=""):
    return f"## Findings\n\n{finding}\n\nVERDICT: {verdict}\n"


PASS = report("PASS")
BLOCKS = report("CHANGES_NEEDED", "### F1 blocking: A fault\n\nIn a.py:3.")
INJECTS = report("CHANGES_NEEDED", "### F1 blocking: An injection\n\nIn b.py:3.")
NEEDS = report("NEEDS_YOU", "### F1 needs you: A call")


class Case(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tools, self.source = Tools(self.root), FakeSource()
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)
        by = {s["id"]: s for s in profiles.build("M-medium", profiles.shipped()["M-medium"])["steps"]}
        later = {"id": "qa", "kind": "agent", "prompt": "implement.md", "verdict": ["PASS", "FAILED"], "then": {"FAILED": {"goto": "implement", "max": 2, "prompt": "fix.md"}}}
        steps = [{"id": "implement", "kind": "agent", "prompt": "implement.md"}, by["ai-review"], by["security"], later]
        self.run = self.engine.start("r", "1", self.root, "main", {"name": "x", "steps": steps}, self.source)
        self.files = self.engine.store.files(self.run)

    def at(self):
        return self.run.current["id"]

    def finish(self, text="Done\n"):
        step = self.at()
        if step in SAW:
            self.tools.saw[self.run.checking] = SAW[step]
        self.tools.build += step == "implement"
        (self.files / f"{step}.md").write_text(text)
        self.tools.statuses[self.run.step_agent or self.run.agent] = "idle"
        self.run = self.engine.advance(self.run)
        if step == "implement" and self.run.status == "running" and self.at() == step:
            self.finish(text)  # a second send-back asks for a design note first

    def through(self, *texts):
        for text in texts:
            self.finish(text)

    def stack(self):
        below = self.engine.start("r", "0", self.root, "main", {"name": "x", "steps": []}, self.source)
        below.branch = "workshop/0"
        self.engine.store.save(below)
        self.run.below, self.run.below_head = "0", "abc123"

    def clash_below(self):
        self.tools.tips, self.tools.ancestor, self.tools.conflict = {"workshop/0": "new"}, False, True

    def count(self, step):
        return len(list(self.files.glob(f"prompt-{step}-*.md")))

    def sent(self, step):
        return (self.files / f"prompt-{step}-{self.count(step)}.md").read_text()


class OneRound(Case):
    def test_security_reads_what_ai_review_blocked_before_anything_goes_back(self):
        self.finish()
        self.assertIn("CHANGES_NEEDED: goes on to security, which reads before", (self.files / "where.md").read_text())
        self.finish(BLOCKS)
        self.assertEqual((self.at(), self.count("implement")), ("security", 1))
        self.assertIn("PASS: leads to what ai-review asked for", (self.files / "where.md").read_text())
        self.finish(INJECTS)
        self.assertEqual((self.at(), self.count("implement"), self.run.rounds), ("implement", 2, 1))
        for name in ("ai-review.md", "security.md", "F1 from security"):
            self.assertIn(name, self.sent("implement"))
        self.assertIn("Sent back by ai-review and security", (self.files / "where.md").read_text())
        self.assertEqual([e["sender"] for e in self.engine.store.events(self.run) if e["type"] == "sent_to"], ["ai-review"])

    def test_a_reviewer_left_out_catches_up_once_the_other_passes(self):
        self.through("Done\n", BLOCKS, PASS)
        first_saw = self.run.seen_by["security"]
        self.tools.fixed = ["a.py"]
        self.finish()
        self.finish(BLOCKS)
        self.assertEqual((self.at(), self.count("security")), ("implement", 1))
        self.finish()
        self.finish(PASS)
        self.assertEqual(self.at(), "security")
        self.assertIn(f"git diff {first_saw} ", self.sent("security"))
        self.finish(PASS)
        self.assertEqual(self.at(), "qa")

    def test_a_passed_reviewer_reads_again_where_its_files_changed(self):
        self.through("Done\n", PASS, INJECTS)
        self.assertIn("security.md", self.sent("implement"))  # one blocking reviewer is named alone
        self.assertNotIn("asked for changes too", self.sent("implement"))
        self.tools.fixed = ["a.py"]
        self.finish()
        self.assertEqual((self.at(), self.count("ai-review")), ("ai-review", 2))
        self.finish(PASS)
        self.assertEqual(self.at(), "security")

    def test_a_blocking_reviewer_reads_again_where_no_file_changed(self):
        self.through("Done\n", PASS, INJECTS, "## Disputed\n\n- F1 from security: it's quoted\n")
        self.assertEqual((self.at(), self.count("ai-review"), self.count("security")), ("security", 1, 2))

    def test_a_fix_qa_asked_for_is_read_by_both_before_qa(self):
        self.through("Done\n", PASS, PASS, report("FAILED"))
        self.tools.fixed = ["b.py"]
        self.finish()
        self.assertEqual((self.at(), self.count("ai-review")), ("security", 1))
        self.finish(PASS)
        self.assertEqual(self.at(), "ai-review")
        self.finish(PASS)
        self.assertEqual((self.at(), self.count("security")), ("qa", 2))  # and both passing goes on


class Stops(Case):
    def test_needs_you_stops_after_security_and_an_answer_reads_ai_review_alone(self):
        self.through("Done\n", report("NEEDS_YOU", "### F1 needs you: A call"))
        self.assertEqual(self.at(), "security")
        self.finish(PASS)
        self.assertEqual((self.run.status, self.at()), ("parked", "ai-review"))
        self.run = self.engine.answer(self.run, "Keep it")
        self.assertEqual((self.at(), self.count("ai-review")), ("ai-review", 2))
        self.finish(PASS)
        self.assertEqual((self.at(), self.count("security")), ("qa", 1))

    def cap(self):
        self.tools.fixed = ["a.py", "b.py"]
        self.through("Done\n", BLOCKS, PASS, "Done\n", BLOCKS, PASS, "Done\n", BLOCKS)
        self.assertEqual((self.run.status, self.at()), ("running", "security"))
        self.finish(INJECTS)
        self.assertEqual((self.run.status, self.at()), ("parked", "ai-review"))
        self.assertIn("ai-review still says CHANGES_NEEDED after 2 rounds.", self.run.reason)

    def test_a_pass_at_a_cap_sends_back_the_other_findings_without_another_read(self):
        self.cap()
        reads = self.count("security")
        self.run = self.engine.accept(self.run)
        self.assertEqual((self.at(), self.count("security")), ("implement", reads))
        self.assertNotIn("ai-review.md", self.sent("implement"))
        self.assertIn("security.md", self.sent("implement"))
        self.tools.fixed = []
        self.finish()
        self.assertEqual((self.at(), self.count("ai-review")), ("security", 3))

    def test_both_at_their_cap_stop_at_ai_review_and_then_at_security(self):
        self.tools.fixed = ["a.py", "b.py"]
        self.through(*["Done\n", BLOCKS, INJECTS] * 3)
        self.assertEqual((self.run.status, self.at()), ("parked", "ai-review"))
        self.run = self.engine.accept(self.run)
        self.assertEqual((self.run.status, self.at()), ("parked", "security"))

    def test_a_reviewer_left_out_reads_before_the_other_stops(self):
        self.through("Done\n", PASS, INJECTS)
        self.tools.fixed = ["b.py"]  # not a file `ai-review` reviewed
        self.through("Done\n", INJECTS, "Done\n", INJECTS)
        self.assertEqual((self.run.status, self.at()), ("running", "ai-review"))
        self.finish(PASS)
        self.assertEqual((self.run.status, self.at()), ("parked", "security"))

    def test_a_hand_pass_of_a_reviewer_that_never_read_leaves_its_next_read_whole(self):
        self.through("Done\n", PASS)
        self.engine._park(self.run, "security ran past its time limit.", "broken")
        self.run = self.engine.accept(self.run)
        self.assertNotIn("security", self.run.seen_by)

    def test_a_restarted_builder_is_still_told_both_reports(self):
        self.through("Done\n", BLOCKS, INJECTS)
        self.run.next_prompt, self.run.sent_back, _ = self.run.prompted_with
        self.run.phase = ""
        self.run = self.engine.advance(self.run)
        self.assertIn("F1 from security", self.sent("implement"))

    def test_a_rethink_at_a_cap_lists_the_findings_of_both(self):
        self.cap()
        self.run = self.engine.rethink(self.run)
        self.assertIn("- F1: A fault", self.sent("implement"))
        self.assertIn("- F1 from security: An injection", self.sent("implement"))

    def test_the_leads_note_at_a_cap_lists_the_findings_of_security(self):
        self.cap()
        with mock.patch.object(lead, "judge_stop", return_value={"retry": True, "why": "clear"}):
            seen = lead.consult_capped(self.engine, self.run, {})
        self.assertIn("- F1 from security: An injection", seen["note"])


class OldState(Case):
    """Each way back to a reviewer, with what an earlier read left on record."""

    AGAIN = "it's here again"

    def whole(self, step):
        self.assertNotIn(self.AGAIN, self.sent(step))

    def still(self):
        """A tree that stays the same until a build changes it."""
        self.tools.snapshot = lambda work: f"{self.tools.build}.same"

    def parked(self):
        self.engine._park(self.run, f"{self.at()} ran past its time limit.", "broken")

    def test_retry_to_security_after_files_moved_leaves_ai_review_its_own_tree(self):
        self.through("Done\n", PASS, PASS)
        mine = self.run.seen_by["ai-review"]
        self.parked()
        self.tools.fixed = ["a.py"]
        self.tools.build += 1
        self.run = self.engine.retry(self.run, to="security")
        self.finish(PASS)
        self.assertEqual(self.at(), "ai-review")
        self.assertIn(f"git diff {mine} ", self.sent("ai-review"))

    def test_a_plain_retry_of_a_stopped_reviewer_reads_it_again_and_keeps_the_other(self):
        self.through("Done\n", BLOCKS)
        self.parked()
        self.run = self.engine.retry(self.run)
        self.assertEqual((self.at(), self.count("security")), ("security", 2))
        self.finish(PASS)
        self.assertEqual((self.at(), self.count("ai-review")), ("implement", 1))

    def test_an_answer_at_security_keeps_the_findings_of_ai_review(self):
        self.through("Done\n", BLOCKS)
        self.parked()
        self.run = self.engine.answer(self.run, "Carry on")
        self.finish(PASS)
        self.assertEqual(self.at(), "implement")
        self.assertIn("ai-review.md", self.sent("implement"))

    def test_a_reject_from_a_gate_to_security_leaves_ai_review_passed(self):
        self.still()
        self.run.pipeline["steps"][-1] = {"id": "approve", "kind": "gate", "report": "implement"}
        self.through("Done\n", PASS, PASS)
        self.assertEqual((self.run.status, self.at()), ("waiting", "approve"))
        self.run = self.engine.reject(self.run, "Look again", to="security")
        self.assertEqual(self.at(), "security")
        self.whole("security")
        self.finish(PASS)
        self.assertEqual((self.at(), self.count("ai-review")), ("approve", 1))

    def test_a_retry_to_ai_review_reads_both_whole(self):
        self.through("Done\n", PASS, PASS)
        self.parked()
        self.run = self.engine.retry(self.run, to="ai-review")
        self.whole("ai-review")
        self.finish(PASS)
        self.assertEqual((self.at(), self.count("security")), ("security", 2))
        self.whole("security")
        self.assertEqual(self.run.reads["ai-review"][1], "PASS")
        self.assertNotIn("security", self.run.seen_by)

    def test_a_rethink_at_a_cap_reads_both_whole(self):
        self.tools.fixed = ["a.py", "b.py"]
        self.through(*["Done\n", BLOCKS, PASS] * 3)
        self.run = self.engine.rethink(self.run)
        self.assertEqual((self.run.reads, self.run.seen_by), ({}, {}))
        self.finish()
        self.whole("ai-review")
        self.finish(PASS)
        self.assertEqual(self.at(), "security")
        self.whole("security")

    def test_a_hand_pass_of_ai_review_leaves_its_next_read_whole(self):
        self.finish()
        self.parked()
        self.run = self.engine.accept(self.run)
        self.finish(PASS)
        theirs = self.run.seen_by["security"]
        self.finish(report("FAILED"))
        self.tools.fixed = ["a.py"]
        self.finish()
        self.assertEqual(self.at(), "ai-review")
        self.whole("ai-review")
        self.assertNotIn(f"git diff {theirs} ", self.sent("ai-review"))

    def test_a_read_on_record_with_no_tree_is_read_again_in_full(self):
        self.still()
        self.through("Done\n", PASS, PASS)
        del self.run.seen_by["security"]  # its `passed` entry stays, which would skip the read
        self.run.reads["security"] = ["", "PASS"]
        self.run.step, self.run.phase = self.run.index_of("security"), ""
        self.run = self.engine.advance(self.run)
        self.assertEqual((self.at(), self.count("security")), ("security", 2))
        self.whole("security")
        self.finish(PASS)
        self.assertEqual(self.at(), "qa")

    def test_a_reviewer_with_no_second_prompt_still_records_what_it_read(self):
        del self.run.pipeline["steps"][2]["again"]
        self.through("Done\n", PASS, PASS)
        self.assertEqual(self.at(), "qa")

    def test_an_engine_restart_in_the_middle_of_a_read_keeps_the_record(self):
        self.through("Done\n", BLOCKS)
        self.engine = Engine(self.tools, Store(self.root / "state"), lambda run: self.source, FakeThrottle(), clock=lambda: 1000.0)
        self.run = self.engine.store.load("r", "1")
        self.finish(PASS)
        self.assertEqual(self.at(), "implement")
        self.assertIn("ai-review.md", self.sent("implement"))

    def test_a_run_started_again_has_read_nothing(self):
        self.through("Done\n", PASS)
        self.run = self.engine.start("r", "1", self.root, "main", self.run.pipeline, self.source, restart=True)
        self.assertEqual((self.run.reads, self.run.seen_by), ({}, {}))

    def test_where_names_the_step_after_both_while_ai_review_catches_up(self):
        self.through("Done\n", INJECTS, PASS)
        self.tools.fixed = ["a.py"]  # not a file `security` reviewed
        self.finish()
        self.assertEqual(self.at(), "ai-review")
        self.assertIn("- PASS: goes on to qa, though security reads first", (self.files / "where.md").read_text())

    def line(self, verdict):
        return next(one for one in (self.files / "where.md").read_text().splitlines() if one.startswith(f"- {verdict}:"))

    def test_where_parks_a_reviewer_at_its_cap_once_the_other_passed(self):
        self.through("Done\n", PASS, INJECTS)
        self.tools.fixed = ["b.py"]
        self.through("Done\n", INJECTS, "Done\n")
        self.assertEqual(self.at(), "security")
        self.assertIn("parks the run", self.line("CHANGES_NEEDED"))
        self.assertIn("though ai-review reads first", self.line("CHANGES_NEEDED"))

    def test_where_says_a_held_stop_wins_over_the_route_of_security(self):
        self.through("Done\n", report("NEEDS_YOU", "### F1 needs you: A call"))
        self.assertIn("leads to what ai-review asked for", self.line("CHANGES_NEEDED"))
        self.assertNotIn("with these findings", self.line("CHANGES_NEEDED"))  # the stop of `ai-review` acts alone

    def test_where_says_a_reviewer_with_no_tree_on_record_still_has_to_read(self):
        self.through("Done\n", PASS)
        self.run.reads["ai-review"] = ["", "PASS"]
        self.engine.save(self.run)
        self.assertIn("goes on to ai-review, which still has to read", self.line("PASS"))

    def test_a_finding_settled_with_no_report_keeps_a_tree(self):
        self.finish()
        self.finish(BLOCKS)
        self.run.checking = self.run.reviewed = ""
        ai = self.run.pipeline["steps"][1]
        (self.files / "ai-review.md").unlink()
        self.engine._record_findings(self.run, ai, "waved", "x")
        kept = [one["tree"] for one in ledger.load(self.files / ledger.FILE).values()]
        self.assertTrue(kept and all(kept), kept)

    def test_a_run_on_a_pr_is_never_paired(self):
        self.run.replying = True
        self.assertIsNone(self.run.reviewers())


class Kept(Case):
    TESTED = report("CHANGES_NEEDED", "### F1 blocking: A fault\n\nTest: t.Case.test\nFiles: tests/t.py")

    def test_the_tests_of_ai_review_outlast_the_read_of_security(self):
        self.run.commands = {"test": "run $TEST"}
        self.tools.proof_trees = ["read"]
        self.finish()
        copy = self.files / "finding-tests/F1/tests/t.py"
        copy.parent.mkdir(parents=True)
        copy.write_text("test")
        self.tools.read_file = lambda path: path.read_text() if path.exists() else None
        self.through(self.TESTED, PASS)
        self.assertIn("TEST=t.Case.test", self.sent("implement"))

    def test_a_dispute_of_securitys_finding_leaves_the_test_of_ai_review_on(self):
        said = "## Disputed\n\n- F1 from security: no\n- F2 from ai-review: no\n- F3: no\n"
        self.assertEqual(disputed(said, self.run.pipeline["steps"]), {"security:F1", "F2", "F3"})

    def test_a_round_from_both_counts_as_one_failed_fix_for_each(self):
        self.through("Done\n", BLOCKS, INJECTS, "Done\n")
        self.assertEqual([a["sender"] for a in self.run.premises["implement"]], ["ai-review security"])
        self.tools.fixed = ["a.py"]
        self.engine._check_passed(self.run, "ai-review")
        self.assertEqual([a["sender"] for a in self.run.premises["implement"]], ["security"])
        self.engine._check_passed(self.run, "security")
        self.assertEqual(self.run.premises["implement"], [])


    def test_a_run_saved_before_the_update_goes_back_straight_from_ai_review(self):
        saved = self.engine.store.path("r", "1")
        data = json.loads(saved.read_text())
        for name in ("together", "reads", "senders"):
            del data[name]
        saved.write_text(json.dumps(data))
        self.run = self.engine.store.load("r", "1")
        self.through("Done\n", BLOCKS)
        self.assertEqual((self.at(), self.count("security")), ("implement", 0))


class SteppedBetween(Case):
    """A step workshop puts in between the two, as a conflict does."""

    def held(self, text, clash=False):
        """`ai-review` reads, and the branch below clashes before `security` starts."""
        self.stack()
        self.finish()
        self.clash_below()
        if clash:  # a step of `fix-conflict`, which stands between the two the same way
            self.run.pipeline["steps"].insert(self.run.index_of("security"), {"id": "fix-conflict", "kind": "agent", "prompt": "implement.md", "clash": True})
        self.finish(text)
        self.assertEqual(self.at(), "restack")
        self.tools.ancestor, self.tools.conflict = True, False
        self.finish(report("DONE"))

    def joined(self):
        """Passes the steps put in, then `security` reports."""
        while self.at() != "security":
            self.finish()
        self.finish(INJECTS)

    def test_both_reports_go_back_in_one_round(self):
        self.held(BLOCKS)
        self.joined()
        self.assertEqual((self.at(), self.run.rounds), ("implement", 1))
        self.assertIn("`security` asked for changes too", self.sent("implement"))

    def test_needs_you_stops_once_security_has_read(self):
        self.held(NEEDS, clash=True)
        self.joined()
        self.assertEqual((self.run.status, self.at()), ("parked", "ai-review"))


class Restacked(Case):
    """The branch below clashes after the reviewers sent work back, and before `implement` starts."""

    SAVED = ("fix.md", "ai-review")

    def sent_back(self, ai=BLOCKS, security=INJECTS, held=""):
        self.stack()
        self.through("Done\n", ai)
        self.clash_below()
        self.engine.throttle.held = held  # set once `security` has started, so it holds `restack`
        self.finish(security)
        self.assertEqual(self.at(), "restack")

    def moved(self):
        self.tools.ancestor, self.tools.conflict = True, False
        self.finish(report("DONE"))

    def saved(self):
        return self.run.next_prompt, self.run.sent_back

    def fixes(self, *reviewers):
        self.assertEqual(self.at(), "implement")
        for name in SAW:
            self.assertEqual(f"{name}.md" in self.sent("implement"), name in reviewers, name)

    def test_restack_gets_its_own_prompt(self):
        self.sent_back()
        self.assertIn(f"{self.files}/onto.md", self.sent("restack"))
        for name in SAW:
            self.assertNotIn(f"{name}.md", self.sent("restack"))

    def test_only_the_step_after_restack_is_told_of_the_finding_tests(self):
        told = "\n\nMake the failing tests of the reviewers pass."
        self.engine._told_tests = lambda run: told
        self.sent_back()
        self.assertNotIn(told, self.sent("restack"))
        self.moved()
        self.assertIn(told, self.sent("implement"))

    def test_what_became_of_a_protected_diff_is_still_told_after_restack(self):
        self.sent_back(held="usage")
        self.run.edit_told = "The diff was not applied."
        self.engine.throttle.held = ""
        self.run = self.engine.advance(self.run)
        self.moved()
        self.assertIn("The diff was not applied.", self.sent("implement"))

    def test_the_saved_prompt_waits_until_restack_is_done(self):
        self.sent_back(held="usage")
        self.assertEqual((self.count("restack"), self.saved()), (0, self.SAVED))
        self.engine.throttle.held = ""
        self.run = self.engine.advance(self.run)
        self.assertEqual((self.count("restack"), self.saved()), (1, self.SAVED))
        self.engine.throttle.held = "usage"
        self.moved()
        self.assertEqual((self.at(), self.saved()), ("implement", self.SAVED))
        self.assertNotIn("restack", self.run.premises)
        self.engine.throttle.held = ""
        self.run = self.engine.advance(self.run)
        self.fixes("ai-review", "security")

    def test_one_reviewers_findings_wait_too(self):
        self.sent_back(PASS, INJECTS)
        self.moved()
        self.fixes("security")

    def restarted(self):
        self.run = self.engine.advance(self.run)
        self.assertEqual((self.count("restack"), self.saved()), (2, self.SAVED))
        self.assertNotIn("ai-review.md", self.sent("restack"))
        self.moved()
        self.fixes("ai-review", "security")

    def test_a_restack_whose_agent_went_is_started_again(self):
        self.sent_back()
        self.tools.statuses[self.run.step_agent] = "gone"
        self.restarted()

    def test_a_restack_that_ran_out_of_time_is_started_again(self):
        self.sent_back()
        self.engine.clock = lambda: 4000.0  # past its 45 minutes, and short of twice that
        self.restarted()

    def failed(self):
        self.sent_back()
        self.finish(report("FAILED"))
        self.assertEqual((self.run.status, self.at(), self.saved()), ("parked", "restack", self.SAVED))

    def test_a_retry_of_a_parked_restack_keeps_the_findings(self):
        self.failed()
        self.run = self.engine.retry(self.run)
        self.assertNotIn("ai-review.md", self.sent("restack"))
        self.moved()
        self.fixes("ai-review", "security")

    def test_a_restack_stopped_with_a_note_keeps_the_findings(self):
        self.sent_back()
        note.note(self.engine, ["note", "1", "Take their side.", "--stop", "--no-done-line"])
        self.run = self.engine.store.load("r", "1")
        self.assertEqual((self.run.status, self.at(), self.saved()), ("parked", "restack", self.SAVED))
        self.run = self.engine.retry(self.run)
        self.moved()
        self.fixes("ai-review", "security")

    def test_a_pass_of_a_parked_restack_keeps_the_findings(self):
        self.failed()
        self.tools.ancestor, self.tools.conflict = True, False  # moved by hand
        self.run = self.engine.accept(self.run)
        self.fixes("ai-review", "security")


class ClashFix(Case):
    def test_fix_conflict_uses_up_the_prompt_qa_sends_it_back_with(self):
        first, qa = self.run.pipeline["steps"][0], self.run.pipeline["steps"][-1]
        fix = {"id": "fix-conflict", "kind": "agent", "prompt": "implement.md", "clash": True}
        self.run.pipeline["steps"] = [first, fix, qa | {"then": {"FAILED": {"goto": "fix-conflict", "max": 2, "prompt": "fix-conflict.md"}}}]
        self.through("Done\n", "Done\n", report("FAILED"))
        self.assertIn("mechanical", self.sent("fix-conflict"))
        self.assertEqual((self.run.next_prompt, self.run.sent_back), ("", ""))
        self.finish()
        self.assertEqual(self.at(), "qa")
        self.assertNotIn("mechanical", self.sent("qa"))


class SentOn(Case):
    """A send past a review does all that a pass by hand does for it."""

    def stop(self):
        for _ in range(2):
            self.tools.statuses[self.run.step_agent or self.run.agent] = "gone"
            self.run = self.engine.advance(self.run)
        self.assertEqual(self.run.status, "parked")

    def passed(self):
        return [e["step"] for e in self.engine.store.events(self.run) if e["type"] == "passed"]

    def test_a_review_it_goes_past_never_reads_again(self):
        self.stop()
        self.run = self.engine.send_to(self.run, "security", "Go on")
        self.assertEqual((self.at(), self.passed()), ("security", ["implement", "ai-review"]))
        self.finish(PASS)
        self.assertEqual((self.at(), self.count("ai-review")), ("qa", 0))

    def test_findings_held_from_before_the_stop_are_passed_too(self):
        self.through("Done\n", BLOCKS)
        self.stop()
        self.run = self.engine.send_to(self.run, "qa", "Go on")
        self.assertEqual((self.at(), self.passed()), ("qa", ["security", "ai-review"]))
        [said] = [text for text in self.source.reports if "Sent on to qa" in text]
        self.assertIn("leaving out no step. Still open: F1 from ai-review.", said)

    def test_a_verdict_on_older_files_holds_nothing(self):
        self.through("Done\n", PASS)
        self.stop()
        self.tools.build, self.tools.fixed = self.tools.build + 1, ["a.py"]  # a person changed what it read
        self.run = self.engine.send_to(self.run, "qa", "Go on")
        self.assertEqual((self.at(), self.passed()), ("qa", ["security", "ai-review"]))

    def test_a_review_that_still_stands_is_not_passed_by_hand(self):
        self.through("Done\n", PASS)
        self.stop()
        self.run = self.engine.send_to(self.run, "qa", "Go on")
        self.assertEqual((self.at(), self.passed()), ("qa", ["security"]))

    def test_a_send_within_a_conflict_fix_leaves_the_reviews_to_read_the_merge(self):
        self.through("Done\n", PASS, PASS)
        self.run.pipeline["steps"][self.run.step : self.run.step] = [{"id": name, "kind": "agent", "prompt": "implement.md", "clash": True} for name in ("fix-conflict", "fix-check")]
        self.run.base_tip, self.run.status, self.run.phase = "tip", "parked", ""
        self.tools.build, self.tools.fixed = self.tools.build + 1, ["a.py", "b.py"]  # the merge changed what both read
        self.run = self.engine.send_to(self.run, "fix-check", "Go on")
        self.assertEqual((self.at(), self.passed()), ("fix-check", ["fix-conflict"]))


class Backstop(Case):
    """The pairing is broken on purpose once `ai-review` has read."""

    def broken(self, text):
        self.through("Done\n", text)
        patch = mock.patch("workshop.store.read_together", return_value=None)
        patch.start()
        self.addCleanup(patch.stop)
        self.finish(PASS)

    def test_held_findings_go_back_before_the_next_step(self):
        self.broken(BLOCKS)
        self.assertEqual((self.at(), self.run.rounds), ("implement", 1))
        self.assertIn("ai-review.md", self.sent("implement"))
        self.through("Done\n", PASS, PASS)
        self.assertEqual(self.at(), "qa")

    def test_a_held_question_stops_the_run(self):
        self.broken(NEEDS)
        self.assertEqual((self.run.status, self.at()), ("parked", "ai-review"))
        self.run = self.engine.accept(self.run)
        self.assertEqual((self.run.status, self.at()), ("running", "security"))
        self.finish(PASS)
        self.assertEqual(self.at(), "qa")

    def test_a_pass_on_files_that_changed_since_is_read_again(self):
        self.tools.fixed = ["a.py"]
        self.through("Done\n", PASS, PASS)
        self.tools.build += 1  # as a restack does
        self.finish(PASS)
        self.assertEqual((self.at(), self.count("ai-review")), ("ai-review", 2))


if __name__ == "__main__":
    unittest.main()
