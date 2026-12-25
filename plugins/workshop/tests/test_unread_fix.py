"""Work on a conflict that no `ai-review` has read holds the tick and is in the handover: features/land.md."""

import isolation  # noqa: F401
import json
import random
import sys
import unittest
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_engine_keeping as keeping  # noqa: E402  modules, so their tests don't run again here
import test_engine_reviews as approvals  # noqa: E402
import test_land as lands  # noqa: E402
from fakes import Case, stacked_on_a_conflict, to_draft  # noqa: E402
from workshop.engine_base import VERDICTS  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.store import Run  # noqa: E402
from workshop.without_me import review_hold  # noqa: E402

LINE = "- An agent worked on a conflict, and no `ai-review` of this run has passed since."
HELD = "an agent worked on a conflict, and no AI review has passed since"


def delivered(case, reviewed=True):
    """The run of `Lands`, taken on to a draft at `a1`, with or without an `ai-review` step."""
    case.tools.heads = ["a1"]
    if reviewed:
        run = Case.to_verify(case)
        return case.finish_agent(run, run.step_agent, "ai-review", "VERDICT: PASS\n")
    pipeline = to_draft()
    pipeline["steps"] = [s for s in pipeline["steps"] if s["id"] != "ai-review"]
    run = case.engine.start("repo", "DE-1", case.root, "main", pipeline, case.source)
    run = case.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
    return case.finish_agent(run, run.step_agent or run.agent, "build")


class Tick(unittest.TestCase):
    def draft(self, **how):
        self.case = lands.Lands("test_it_merges_at_the_head_it_read_and_logs_it")
        self.addCleanup(self.case.doCleanups)
        self.case.to_verify = partial(delivered, self.case, **how)
        self.case.setUp()
        self.engine, self.tools = self.case.engine, self.case.tools
        self.case.change(phase="", unvetted="", step=len(self.case.run_.pipeline["steps"]))

    def load(self):
        return self.engine.store.load("repo", "DE-1")

    def restack(self, says="VERDICT: DONE\n", head="b2"):
        """The PR below merges, moving onto the base conflicts, and an agent takes it on."""
        stacked_on_a_conflict(self.case, self.load())
        below = self.engine.store.load("repo", "DE-0")
        below.merged_by = "me"
        self.engine.save(below)
        run = self.engine.advance(self.engine.restack(self.load()))
        self.tools.conflict, self.tools.ancestor = False, True
        self.tools.heads, self.tools.ci_head = [head], head
        run = self.case.finish_agent(run, run.step_agent, "restack", says)
        if run.stands == "stop":
            run = self.engine.accept(run)
        self.engine.restack(run)
        run = self.load()
        self.assertEqual((run.stands, run.below, run.pushed), ("finished", "", head))
        self.case.run_ = run
        return run

    def assert_left(self):
        self.assertEqual(self.case.tick(), [])
        self.assertEqual(self.engine.store.read(VERDICTS)["prs"][lands.URL], {"kind": "leave", "why": HELD})

    def review(self, head):
        run = self.load()
        self.engine.store.event(run, "step", step="ai-review", state="done", verdict="PASS")
        self.case.change(passed=run.passed | {"ai-review": ["tree", head]})

    def test_a_restack_an_agent_resolved_after_the_review_is_left_to_the_lead(self):
        self.draft()
        run = self.restack()
        self.assert_left()
        self.assertIn(LINE, self.engine.handover(run))

    def test_it_merges_once_a_review_passes_on_the_head(self):
        for name, passes in (("ai-review", lambda: self.review("b2")), ("independent", lambda: self.case.verdict("PASS", "b2"))):
            with self.subTest(name):
                self.draft()
                self.restack()
                self.assert_left()
                passes()
                self.assertEqual(LINE in self.engine.handover(self.load()), name != "ai-review")
                self.assertEqual(self.case.tick(), [(lands.URL, "b2")])

    def test_a_second_conflict_after_a_passed_review_holds_it_again(self):
        self.draft()
        self.restack()
        self.review("b2")
        self.restack(head="c3")
        self.assert_left()

    def test_an_agent_that_gave_up_before_a_pass_by_hand_still_holds_it(self):
        self.draft()
        run = self.restack(says="VERDICT: FAILED\n", head="a1")  # the head the review passed on
        self.assert_left()
        self.assertIn(LINE, self.engine.handover(run))
        self.assertEqual(run.clashes, 1)  # which auto-approve reads

    def test_a_run_saved_before_the_count_is_held_by_its_events(self):
        self.draft()
        self.engine.store.event(self.load(), "step", step="restack", state="done", verdict="DONE")
        path = self.engine.store.path("repo", "DE-1")
        saved = json.loads(path.read_text(encoding="utf-8"))
        del saved["restack_clashes"]
        path.write_text(json.dumps(saved), encoding="utf-8")
        self.assert_left()

    def test_a_pipeline_with_no_ai_review_is_held_and_told_too(self):
        self.draft(reviewed=False)
        run = self.restack()
        self.assert_left()
        self.assertIn(LINE, self.engine.handover(run))

    def test_a_clean_restack_changes_nothing(self):
        self.draft()
        stacked_on_a_conflict(self.case, self.load())
        self.tools.conflict = False
        below = self.engine.store.load("repo", "DE-0")
        below.merged_by = "me"
        self.engine.save(below)
        run = self.engine.restack(self.load())
        self.assertNotIn(LINE, self.engine.handover(run))
        self.assertEqual(self.case.tick(), [(lands.URL, "a1")])

    def test_it_merges_only_where_no_agents_fix_is_unread(self):
        self.draft()
        self.engine.save(Run(repo="repo", key="reply-9", repo_path=str(self.case.root), base="main", pipeline=to_draft(), pr=lands.URL, stands="finished", replying=True))
        ops = ("restack", "fix-conflict", "ai-review", "reply review", "clean move", "independent")
        for seed in range(200):
            rng = random.Random(seed)
            self.engine.store.root.joinpath("events.jsonl").write_text("", encoding="utf-8")
            head, read, alone, unread, done = "h0", "", "", False, []
            for n in range(rng.randint(1, 7)):
                op = rng.choice(ops)
                done.append(op)
                if op in ("restack", "fix-conflict", "clean move"):
                    head = f"h{n + 1}"
                if op in ("restack", "fix-conflict"):
                    self.engine.store.note("repo", "DE-1", "step", step=op, state="done", verdict="DONE")
                    unread = True
                elif op in ("ai-review", "reply review"):
                    self.engine.store.note("repo", "DE-1" if op == "ai-review" else "reply-9", "step", step="ai-review", state="done", verdict="PASS")
                    read, unread = (head, False) if op == "ai-review" else (read, unread)
                elif op == "independent":
                    self.case.verdict("PASS", head)
                    alone = head
            self.case.change(passed={"ai-review": ["tree", read]})
            for cell in ("S-low", "M-medium", "L-high"):
                merges = alone == head or not unread and (read == head or cell.endswith("-low"))
                why = review_hold(self.engine, "repo", lands.URL, cell, head, head, head)
                self.assertEqual(not why, merges, (seed, cell, done, why))


class ClashAtCi(unittest.TestCase):
    def clashed(self, *files):
        self.case = keeping.WorkItemCi("test_a_fixed_clash_is_checked_pushed_and_waits_for_ci_afresh")
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        run = self.case.clashing()
        self.case.tools.clashes = files
        return self.case.later(run)

    def test_the_handover_says_an_agent_resolved_it(self):
        run = self.clashed("a.py")
        run = self.case.resolved(run)
        self.assertIn(LINE, self.case.engine.handover(run))

    def test_a_clean_merge_of_the_base_says_nothing(self):
        run = self.clashed()
        self.assertEqual(run.current["id"], "qa")
        self.assertNotIn(LINE, self.case.engine.handover(run))


OWN_FIX = """steps = ["resolve", "qa", "ci"]

[step.resolve]
stage = "Fix"
kind = "agent"
prompt = "fix-conflict.md"
verdict = ["FIXED", "NEEDS_YOU"]
then.NEEDS_YOU = { park = "A conflict needs your call." }

[step.qa]
stage = "Fix"
then.FAILED = { goto = "resolve", max = 2, prompt = "fix-conflict.md" }

[step.ci]
stage = "Fix"
then.FAILED = { goto = "resolve", max = 2, prompt = "fix-conflict.md" }
"""


def own_fix(root, name):
    path = root / ".workshop" / "pipelines" / f"{name}.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(OWN_FIX, encoding="utf-8")


class OwnStepName(unittest.TestCase):
    def test_a_clash_fixed_at_ci_under_the_repos_own_name_is_told(self):
        case = keeping.WorkItemCi("test_a_fixed_clash_is_checked_pushed_and_waits_for_ci_afresh")
        self.addCleanup(case.doCleanups)
        case.setUp()
        own_fix(case.root, "fix-conflict")
        run = case.clashing()
        case.tools.clashes = ("a.py",)
        run = case.later(run)
        self.assertEqual(run.current["id"], "resolve")
        self.assertIn(LINE, case.engine.handover(run))

    def test_a_conflict_run_on_the_repos_own_pipeline_is_unread(self):
        case = keeping.FixingConflicts("test_a_conflict_resolved_is_checked_pushed_and_watched_until_it_passes")
        self.addCleanup(case.doCleanups)
        case.setUp()
        own_fix(case.root, "mine")
        run = case.engine.start("r", "conflict-7", case.root, "main", load("mine", case.root, "r"), case.source, pr=case.URL, fixing=True, resolving=True)
        self.assertTrue(case.engine.unread_fix([run], case.engine.store.events(run)))


class ReusedStep(unittest.TestCase):
    def test_a_clash_fixed_by_a_step_the_run_already_had_is_unread(self):
        case = keeping.FixingCi("test_a_drafts_fix_is_pushed_and_watched_until_it_passes")
        self.addCleanup(case.doCleanups)
        case.setUp()
        own_fix(case.root, "fix-ci")
        own_fix(case.root, "fix-conflict")
        run = case.engine.start("r", "ci-7", case.root, "main", load("fix-ci", case.root, "r"), case.source, pr=case.URL, fixing=True)
        (case.engine.store.files(run) / "resolve.md").write_text("VERDICT: FIXED\n", encoding="utf-8")
        case.tools.statuses[run.agent] = "idle"
        run = case.engine.advance(run)
        run = case.engine.advance(run) if run.current["id"] == "qa" else run
        self.assertFalse(case.engine.unread_fix([run], case.engine.store.events(run)))
        case.tools.mergeable, case.tools.tips, case.tools.absent = "CONFLICTING", {"main": "newbase"}, frozenset({"newbase"})
        case.tools.clashes = ("a.py",)
        run = case.later(run)
        self.assertEqual((run.current["id"], run.clashes), ("resolve", 1))
        self.assertTrue(case.engine.unread_fix([run], case.engine.store.events(run)))


class GaveUp(unittest.TestCase):
    def test_a_pass_by_hand_still_stops_auto_approve(self):
        case = approvals.AutoApprove("test_an_eligible_s_low_draft_is_marked_ready_without_you")
        self.addCleanup(case.doCleanups)
        case.setUp()
        run = case.restacked("VERDICT: FAILED\n")
        self.assertEqual(run.stands, "stop")
        case.tools.conflict, case.tools.ancestor = False, True
        case.engine.accept(run)
        case.assert_stops_for_you()


if __name__ == "__main__":
    unittest.main()
