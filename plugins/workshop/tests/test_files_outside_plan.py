import isolation  # noqa: F401
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.events import logged_as
from workshop import stats, workstreams  # noqa: E402
from workshop.engine_base import outside_plan  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from fakes import Case, to_draft  # noqa: E402
from test_engine_steps import TEMPLATE  # noqa: E402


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
        return self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")

    def test_a_part_logs_how_many_files_it_changed_outside_its_list(self):
        self.plan(["a.py", "src/"])
        self.tools.diff = [("a.py", 1, 0), ("src/x.py", 1, 0), ("src/y.py", 1, 0), ("README.md", 1, 0), ("srcx.py", 1, 0)]
        self.assertEqual((self.opened().stands, self.counts()), ("finished", [2]))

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
                self.assertEqual(self.opened().stands, "finished")
                self.assertEqual(self.counts(), [])
        self.setUp()
        self.tools.diff = [("b.py", 1, 0)]
        self.assertEqual((self.opened().stands, self.counts()), ("finished", []))

    def test_a_list_from_tasks_or_a_one_pr_design_logs_nothing_and_asks_nothing_of_others(self):
        workstreams.keep_one(self.engine.store, "repo", "DE-1", ["a.py"])
        self.tools.diff = [("b.py", 1, 0)]
        run = self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", "FILES: a.py\nVERDICT: READY\n")
        self.assertEqual(run.files_planned, ["a.py"])
        self.assertIn("build.md", self.tools.prompts[-1][1])
        self.assertNotIn("Others rely on", self.tools.prompts[-1][1])
        run = self.finish_agent(run, run.step_agent, "build")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertEqual((run.stands, self.counts()), ("finished", []))

    def test_a_count_that_cant_be_read_still_opens_the_pr_and_says_why(self):
        self.plan(["a.py"])
        self.tools.diff = ToolError("git diff failed: bad revision")
        run = self.opened()
        failed = [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed" and e["reason"].startswith("files")]
        self.assertEqual((run.stands, self.tools.created, self.counts()), ("finished", 1, []))
        self.assertEqual(failed, ["files outside the plan: git diff failed: bad revision"])

    def test_a_second_sign_off_without_a_parts_list_drops_the_old_one_and_so_logs_nothing(self):
        self.plan(["a.py"])
        self.plan(None)
        self.assertIsNone(workstreams.planned(self.engine.store, "repo", "DE-1"))
        self.tools.diff = [("b.py", 1, 0)]
        self.opened()
        self.assertEqual(self.counts(), [])

    def test_a_sign_off_that_ends_in_one_pr_drops_the_lists_an_earlier_split_kept(self):
        workstreams.split(self.engine.store, "repo", [("DE-1", ""), ("DE-2", "DE-1")], "design", {"DE-1": ["a.py"], "DE-2": ["b.py"]})
        workstreams.drop_owns(self.engine.store, "repo", "DE-1")
        self.assertEqual([workstreams.planned(self.engine.store, "repo", k) for k in ("DE-1", "DE-2")], [None, None])
        self.assertEqual(len(workstreams.find(self.engine.store, "repo/DE-2")[1]["work_items"]), 2)

    def test_a_later_talk_on_a_part_drops_only_that_parts_list(self):
        workstreams.split(self.engine.store, "repo", [("DE-1", ""), ("DE-2", "DE-1")], "design", {"DE-1": ["a.py"], "DE-2": ["b.py"]})
        workstreams.drop_owns(self.engine.store, "repo", "DE-2")
        self.assertEqual([workstreams.planned(self.engine.store, "repo", k) for k in ("DE-1", "DE-2")], [["a.py"], None])

    def test_a_log_entry_keeps_the_lists(self):
        self.plan(["a.py"])
        workstreams.append(self.engine.store, "repo--DE-1", [{"work_item": "repo/DE-1", "kind": "order", "text": "Moved."}])
        self.assertEqual(workstreams.planned(self.engine.store, "repo", "DE-1"), ["a.py"])

    def test_a_pr_that_was_closed_and_opened_again_is_counted_again(self):
        self.plan(["a.py"])
        self.tools.diff = [("b.py", 1, 0)]
        run = self.opened()
        self.tools.pr = ""  # closed, so find_pr lists nothing
        self.tools.create_pr = lambda work, branch, base, title, body: "https://example.test/pr/2"
        run.step, run.phase = next(n for n, step in enumerate(run.pipeline["steps"]) if step["id"] == "open-pr"), ""
        self.engine._draft_pr(run)
        self.assertEqual((run.pr, self.counts()), ("https://example.test/pr/2", [1, 1]))

    def test_a_pr_an_agent_opened_itself_is_counted(self):
        self.plan(["a.py"])
        self.tools.diff = [("b.py", 1, 0)]
        self.tools.pr = "https://example.test/pr/9"
        self.opened()
        self.assertEqual((self.tools.created, self.counts()), (0, [1]))

    def test_a_record_that_cant_be_read_still_opens_the_pr_and_says_why(self):
        bad = self.engine.store.root / workstreams.FOLDER / "other"
        run = self.to_verify()
        bad.mkdir(parents=True)
        (bad / "record.json").write_text("{not json", encoding="utf-8")
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        failed = [e["reason"] for e in self.engine.store.history() if e["type"] == "check_failed" and e["reason"].startswith("files")]
        self.assertEqual((run.stands, self.tools.created, self.counts(), len(failed)), ("finished", 1, [], 1))


class Editing(Case):
    """A pipeline with pr-text, where a PR the run finds is edited before it is counted."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": str(self.root / "none")})
        env.start()
        self.addCleanup(env.stop)

    def plan(self, owns):
        workstreams.split(self.engine.store, "repo", [("DE-1", "")], "design", {"DE-1": owns})

    def counts(self):
        return [e["outside"] for e in self.engine.store.history() if e["type"] == "files_outside_plan"]

    def start(self):
        run = self.engine.start("repo", "DE-1", self.root, "main", to_draft("pr-text"), self.source)
        (Path(run.worktree) / ".github").mkdir(parents=True, exist_ok=True)
        (Path(run.worktree) / ".github/pull_request_template.md").write_text(TEMPLATE, encoding="utf-8")
        return run

    def test_a_failed_pr_edit_on_a_found_pr_is_still_counted_on_the_retry(self):
        self.plan(["a.py"])
        self.tools.diff = [("b.py", 1, 0)]
        self.tools.pr = "https://example.test/pr/9"
        edit, self.tools.edit_pr = self.tools.edit_pr, lambda *a: (_ for _ in ()).throw(ToolError("gh pr edit failed: HTTP 502"))
        run = self.to_verify()
        run = self.finish_agent(run, "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        (self.kept() / "pr.md").write_text("DE-1 Move the facts\n\n## Description\n\nWhy.\n\n## Related Issue\n\nDE-1\n\n## How to revert\n\nRevert the squash commit.", encoding="utf-8")
        run = self.finish_agent(run, "ws-fd420d-de-1-pr-text-1", "pr-text", "VERDICT: READY\n")
        self.assertEqual((run.stands, self.counts()), ("stop", []))
        self.tools.edit_pr = edit
        run = self.engine.retry(run)
        self.assertEqual((run.stands, self.counts()), ("finished", [1]))


def event(kind, key, at="2026-12-05T10:00:00Z", **more):
    return {"at": at, **logged_as(kind), "repo": "r", "key": key, **more}


class Reporting(unittest.TestCase):
    LOG = [
        event("split", "prep-1", parts=["2", "3"]), event("files_outside_plan", "1", outside=1), event("files_outside_plan", "2", outside=0), event("files_outside_plan", "3", outside=4),
        event("split", "prep-4", parts=["5"]), event("files_outside_plan", "4", outside=2), event("files_outside_plan", "5", outside=2),
        event("split", "prep-6", parts=["7"]), event("files_outside_plan", "6", outside=9),
        event("split", "prep-8", parts=["9"]),
    ]

    def test_a_split_is_the_sum_over_its_parts_and_needs_every_part_counted(self):
        self.assertEqual(sorted(stats.outside_by_split([e for e in self.LOG if e["type"] == "split"], self.LOG)), [4, 5])

    def test_the_latest_count_of_a_work_item_stands(self):
        log = [*self.LOG, event("files_outside_plan", "3", outside=0)]
        self.assertEqual(sorted(stats.outside_by_split([e for e in log if e["type"] == "split"], log)), [1, 4])

    def test_the_text_gives_the_median_and_max_and_leaves_the_line_out_with_no_split(self):
        self.assertEqual(stats._outside_plan(self.LOG), ["Files outside a split's plan: median 4.5, max 5 (2 splits)"])
        self.assertEqual(stats._outside_plan([e for e in self.LOG if e["key"] in ("6", "7", "prep-6", "prep-8", "9")]), [])
        self.assertEqual(stats._outside_plan([]), [])

    def test_workshop_stats_prints_the_line_only_with_a_full_split(self):
        base = [event("spent", "1", step="build", turns=1, tokens_in=1, tokens_out=1, minutes=1.0, usd=0.5)]
        self.assertIn("Files outside a split's plan: median 4.5, max 5 (2 splits)", stats.stats([*base, *self.LOG]))
        self.assertNotIn("Files outside", stats.stats([*base, *[e for e in self.LOG if e["key"] in ("6", "7", "prep-6", "prep-8", "9")]]))
