import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.keep import Facts, cleared, decide, fresh  # noqa: E402

RED = [{"name": "test", "state": "FAILURE", "link": ""}]
GREEN = [{"name": "test", "state": "SUCCESS", "link": ""}]
ON = Facts(on=True, now=1000.0)


def health(mergeable="MERGEABLE", checks=GREEN, head="a", state="OPEN"):
    return {"state": state, "draft": True, "mergeable": mergeable, "head": head, "checks": checks}


def entry(**fields):
    return fresh("r", "7", 1000.0) | fields


class Deciding(unittest.TestCase):
    def test_a_green_mergeable_pr_needs_nothing(self):
        self.assertEqual(decide(health(), entry(), ON), ("", ""))

    def test_red_checks_start_a_ci_fix_and_a_conflict_its_own(self):
        self.assertEqual(decide(health(checks=RED), entry(), ON), ("ci", ""))
        self.assertEqual(decide(health("CONFLICTING", []), entry(), ON), ("conflict", ""))

    def test_a_conflict_goes_before_ci(self):
        self.assertEqual(decide(health("CONFLICTING", RED), entry(), ON), ("conflict", ""))
        self.assertEqual(decide(health("CONFLICTING", RED), entry(tried={"conflict": "a"}), ON), ("", ""))

    def test_a_stacked_pr_gets_ci_fixes_and_leaves_conflicts_to_the_restack(self):
        stacked = replace(ON, stacked=True)
        self.assertEqual(decide(health(checks=RED), entry(), stacked), ("ci", ""))
        for checks in (RED, GREEN):
            self.assertEqual(decide(health("CONFLICTING", checks), entry(), stacked), ("", ""))

    def test_unknown_starts_nothing(self):
        self.assertEqual(decide(health("UNKNOWN", RED), entry(), ON), ("", ""))

    def test_pending_checks_start_nothing(self):
        pending = [{"name": "test", "state": "IN_PROGRESS", "link": ""}]
        for mergeable in ("MERGEABLE", "CONFLICTING"):
            self.assertEqual(decide(health(mergeable, pending), entry(), ON), ("", ""))

    def test_each_guard_on_its_own_starts_nothing(self):
        for guard in ("other_run", "working", "rework", "unfinished", "full"):
            with self.subTest(guard=guard):
                self.assertEqual(decide(health(checks=RED), entry(), replace(ON, **{guard: True})), ("", ""))

    def test_the_same_head_is_tried_once_for_each_kind(self):
        tried = entry(tried={"ci": "a"})
        self.assertEqual(decide(health(checks=RED), tried, ON), ("", ""))
        self.assertEqual(decide(health(checks=RED, head="b"), tried, ON), ("ci", ""))
        self.assertEqual(decide(health("CONFLICTING"), tried, ON), ("conflict", ""))

    def test_after_three_pushes_for_an_issue_nothing_more_starts(self):
        used = entry(pushes={"ci": [{}, {}, {}]})
        self.assertEqual(decide(health(checks=RED), used, ON), ("spent", "ci"))
        self.assertEqual(decide(health(checks=RED), used | {"tried": {"ci": "a"}}, ON), ("", ""))
        self.assertEqual(decide(health(), used, ON), ("", ""))
        self.assertEqual(decide(health("CONFLICTING"), used, ON), ("conflict", ""))

    def test_it_is_off_unless_the_repo_turns_it_on(self):
        self.assertEqual(decide(health(checks=RED), entry(), Facts(now=1000.0)), ("stop", "turned off"))

    def test_it_ends_at_the_day_limit(self):
        self.assertEqual(decide(health(checks=RED), entry(), replace(ON, days=2, now=1000.0 + 2 * 86400)), ("stop", "days up"))
        self.assertEqual(decide(health(checks=RED), entry(), replace(ON, days=2, now=1000.0 + 2 * 86400 - 1)), ("ci", ""))

    def test_it_ends_on_a_merge_or_close_whatever_else_holds(self):
        for state in ("MERGED", "CLOSED"):
            self.assertEqual(decide(health(state=state), entry(), Facts(other_run=True)), ("stop", state.lower()))


class Clearing(unittest.TestCase):
    USED = entry(pushes={"ci": [{}], "conflict": [{}]}, heads=["old", "ours"])

    def left(self, **seen):
        return sorted(cleared(self.USED, health(**seen))["pushes"])

    def test_a_conflict_is_over_once_the_pr_merges(self):
        self.assertEqual(self.left(head="ours"), ["ci"])
        self.assertEqual(self.left(head="ours", mergeable="UNKNOWN"), ["ci", "conflict"])

    def test_cis_count_stands_until_someone_else_pushes(self):
        for head in ("ours", "old"):
            self.assertEqual(self.left(head=head, mergeable="CONFLICTING", checks=GREEN), ["ci", "conflict"])
        self.assertEqual(self.left(head="theirs", mergeable="CONFLICTING"), ["conflict"])


if __name__ == "__main__":
    unittest.main()
