import isolation  # noqa: F401

import random
import unittest
from dataclasses import replace
from unittest import mock

import test_finding_1268_fix_run_marks_the_branch as after
from fakes import to_draft
from test_engine_dropping import Case, git
from workshop.engine_base import Park
from workshop.store import Run
from workshop.tools import Lost


class FixRunBeforeARestack(after.FixRunMarksTheBranch):
    """No restack has logged the old commit of the layer below yet. Only `below_head` of the run on the branch has it."""

    def marked(self):
        return sorted(run.key for run in self.engine.store.all() if run.held_theirs)

    def test_a_fix_run_before_the_restack_marks_no_run(self):
        run = self.below_is_rewritten()
        self.a_fix_run_amends_and_pushes(run)
        after_fix = self.marked()
        self.engine.restack(run)
        self.assert_pushed(run)
        after_restack, moved = self.marked(), self.tip()
        self.skip_after_a_move_below(run)
        self.assert_pushed(run)
        self.assertNotEqual(self.tip(), moved)
        self.assertEqual((after_fix, after_restack, self.marked()), ([], [], []))

    def test_their_push_before_the_fix_run_still_marks_each_run(self):
        run = self.below_is_rewritten()
        self.commit(self.other, "theirs")
        self.take_theirs()
        self.a_fix_run_amends_and_pushes(run)
        self.assertEqual(self.marked(), ["ci-1"])
        self.engine.restack(run)
        self.assert_pushed(run)
        self.assertEqual(self.marked(), ["DE-1", "ci-1"])
        was = self.tip()
        git(self.work, "reset", "-q", "--hard", "HEAD~1")
        with self.assertRaisesRegex(Park, "by `other`"):
            self.engine._push(run, self.work)
        self.assertEqual(self.tip(), was)
        self.assertIn("theirs", self.on_origin())

    def test_a_set_mark_stays_set_through_a_fix_run_and_a_restack(self):
        run = self.below_is_rewritten()
        self.engine.store.save(replace(run, held_theirs=True))
        self.a_fix_run_amends_and_pushes(run)
        self.assertEqual(self.marked(), ["DE-1", "ci-1"])
        run = self.engine.store.load("r", "DE-1")
        self.engine.restack(run)
        self.assert_pushed(run)
        self.assertEqual(self.marked(), ["DE-1", "ci-1"])

    def test_a_below_head_git_has_no_commit_for_changes_nothing(self):
        run = self.below_is_rewritten()
        for key, below_head in (("empty", ""), ("unknown", "0" * 40), ("no-name", "not a commit")):
            self.engine.store.save(replace(run, key=key, below_head=below_head))
        self.a_fix_run_amends_and_pushes(run)
        self.assertEqual(self.marked(), [])

    def test_a_below_head_on_another_branch_or_repo_isnt_counted(self):
        for elsewhere in ({"branch": "workshop/de-2"}, {"repo": "r2"}):
            with self.subTest(**elsewhere):
                self.setUp()
                run = self.below_is_rewritten()
                self.engine.store.save(replace(run, **{"key": "DE-2", **elsewhere}))
                run.below_head = ""
                self.engine.store.save(run)
                self.a_fix_run_amends_and_pushes(run)
                self.assertEqual(self.marked(), ["ci-1"])


class ASetMarkStaysSet(Case):
    def test_it_counts_for_each_run_on_the_same_repo_and_branch(self):
        """The rule on generated runs, whatever git says of the commits."""
        outcomes = set()
        for seed in range(200):
            with self.subTest(seed=seed):
                self.setUp()
                pick = random.Random(seed)
                runs = [Run(key=str(n), pipeline=to_draft(), repo=pick.choice(("r", "r2")), repo_path=str(self.root), base="main", branch=pick.choice(("workshop/7", "workshop/8")), held_theirs=pick.random() < 0.3, below_head=pick.choice(("", "0" * 40, "not a commit"))) for n in range(pick.randint(1, 5))]
                for one in runs:
                    self.engine.store.save(one)
                run, tip = pick.choice(runs), pick.choice(("", "1" * 40))
                elsewhere, lost = pick.random() < 0.3, [Lost("abc1234", "ann", "git cherry-pick -x abc1234")] if pick.random() < 0.3 else []
                was = {(r.repo, r.key) for r in runs if r.held_theirs}
                counted = any(r.held_theirs for r in runs if (r.repo, r.branch) == (run.repo, run.branch))
                expected = run.held_theirs or bool(tip) and (counted or elsewhere)
                with mock.patch.object(self.tools, "made_elsewhere", return_value=elsewhere, create=True), mock.patch.object(self.tools, "lost_work", return_value=lost, create=True):
                    for _ in range(2):
                        if expected and lost and tip:
                            with self.assertRaises(Park):
                                self.engine._park_lost(run, self.root, tip)
                        else:
                            self.engine._park_lost(run, self.root, tip)
                        self.assertEqual(run.held_theirs, expected)
                        self.assertLessEqual(was, {(r.repo, r.key) for r in self.engine.store.all() if r.held_theirs})
                outcomes.add((counted, expected))
        self.assertEqual(outcomes, {(False, False), (False, True), (True, False), (True, True)})  # or the seeds missed a case


for name in dir(after.FixRunMarksTheBranch):
    if name.startswith("test_") and name not in vars(FixRunBeforeARestack):
        setattr(FixRunBeforeARestack, name, None)


if __name__ == "__main__":
    unittest.main()
