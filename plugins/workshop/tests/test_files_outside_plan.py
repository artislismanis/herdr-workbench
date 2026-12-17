import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import stats, workstreams  # noqa: E402
from workshop.engine_base import outside_plan  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from fakes import Case  # noqa: E402


class Counting(unittest.TestCase):
    def test_a_file_is_inside_by_name_or_under_a_folder_ending_in_a_slash(self):
        owned = ["a/b.py", "tests/", "x"]
        self.assertEqual(outside_plan(["a/b.py", "tests/t.py", "tests/deep/t.py"], owned), 0)
        self.assertEqual(outside_plan(["a/b.py", "other.py", "docs/x.md"], owned), 2)

    def test_a_name_that_only_starts_like_an_owned_one_is_outside(self):
        self.assertEqual(outside_plan(["a/bc.py", "a/b/c.py"], ["a/b"]), 2)
        self.assertEqual(outside_plan(["a/bc.py", "a/b/c.py"], ["a/b/"]), 1)

    def test_a_moved_file_counts_as_both_its_paths(self):
        self.assertEqual(outside_plan(["old.py", "new.py", "new.py"], ["x.py"]), 2)


class Opening(Case):
    def plan(self, owns, key="DE-1"):
        workstreams.split(self.engine.store, "repo", [(key, "")], "design", {key: owns} if owns is not None else None)

    def counts(self):
        return [e["outside"] for e in self.engine.store.history() if e["type"] == "files_outside_plan"]

    def opened(self):
        run = self.to_verify()
        return self.finish_agent(run, "ws-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")

    def test_a_part_logs_how_many_files_it_changed_outside_its_list(self):
        self.plan(["a.py", "src/"])
        self.tools.diff = [("a.py", 1, 0), ("src/x.py", 1, 0), ("src/y.py", 1, 0), ("README.md", 1, 0), ("srcx.py", 1, 0)]
        self.assertEqual((self.opened().status, self.counts()), ("done", [2]))

    def test_a_part_inside_its_list_logs_zero(self):
        self.plan(["a.py"])
        self.tools.diff = [("a.py", 1, 0)]
        self.opened()
        self.assertEqual(self.counts(), [0])

    def test_the_count_is_logged_once_for_a_pr_not_again_after_rework(self):
        self.plan(["a.py"])
        self.tools.diff = [("b.py", 1, 0)]
        run = self.opened()
        run.step, run.phase = next(n for n, step in enumerate(run.pipeline["steps"]) if step["id"] == "open-pr"), ""
        self.assertEqual(run.pr, "https://example.test/pr/1")
        self.engine._draft_pr(run)
        self.assertEqual(self.counts(), [1])

    def test_a_delivery_outside_a_split_and_a_part_with_no_list_log_nothing(self):
        for owns in (None, []):
            with self.subTest(owns=owns):
                self.setUp()
                self.plan(owns)
                self.tools.diff = [("b.py", 1, 0)]
                self.assertEqual(self.opened().status, "done")
                self.assertEqual(self.counts(), [])
        self.setUp()
        self.tools.diff = [("b.py", 1, 0)]
        self.assertEqual((self.opened().status, self.counts()), ("done", []))

    def test_a_count_that_cant_be_read_still_opens_the_pr_and_says_why(self):
        self.plan(["a.py"])
        self.tools.diff = ToolError("git diff failed: bad revision")
        run = self.opened()
        failed = [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed" and e["reason"].startswith("files")]
        self.assertEqual((run.status, self.tools.created, self.counts()), ("done", 1, []))
        self.assertEqual(failed, ["files outside the plan: git diff failed: bad revision"])


def event(kind, key, at="2026-12-05T10:00:00Z", **more):
    return {"at": at, "type": kind, "repo": "r", "key": key, **more}


class Reporting(unittest.TestCase):
    LOG = [
        event("split", "prep-1", parts=["2", "3"]), event("files_outside_plan", "1", outside=1), event("files_outside_plan", "2", outside=0), event("files_outside_plan", "3", outside=4),
        event("split", "prep-4", parts=["5"]), event("files_outside_plan", "4", outside=2), event("files_outside_plan", "5", outside=2),
        event("split", "prep-6", parts=["7"]), event("files_outside_plan", "6", outside=9),
        event("split", "prep-8", parts=["9"]),
    ]

    def test_a_split_is_the_sum_over_its_parts_and_needs_every_part_counted(self):
        self.assertEqual(sorted(stats.outside_by_split([e for e in self.LOG if e["type"] == "split"], self.LOG)), [4, 5])

    def test_the_latest_count_of_a_ticket_stands(self):
        log = [*self.LOG, event("files_outside_plan", "3", outside=0)]
        self.assertEqual(sorted(stats.outside_by_split([e for e in log if e["type"] == "split"], log)), [1, 4])

    def test_the_text_gives_the_median_and_max_and_leaves_the_line_out_with_no_split(self):
        self.assertEqual(stats._outside_plan(self.LOG), ["Files outside a split's plan: median 4.5, max 5 (2 splits)"])
        self.assertEqual(stats._outside_plan([e for e in self.LOG if e["key"] in ("6", "7", "prep-6", "prep-8", "9")]), [])
        self.assertEqual(stats._outside_plan([]), [])
