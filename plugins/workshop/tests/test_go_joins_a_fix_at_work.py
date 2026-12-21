import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import CI_SETTLE, DROPPED, MERGING, UPDATES  # noqa: E402
from workshop.merging import fix_first  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.shell import ToolError  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case, OnAPr  # noqa: E402

URL = "https://github.com/o/r/pull/9"
SEEN = "a1"  # the head your go was given at. The fix checked out another commit, pushed before it


class GoJoinsAFixAtWork(Case):
    """A go that meets a conflict fix whose checkout it never saw moves to no fix head, and nothing merges."""

    def at_work(self):
        """`merge` in `[lead] act`, and the watch has started workshop's conflict fix before any go."""
        self.engine.acts = frozenset({"merge"})  # so the fix waits for "Push it" at a gate
        delivered = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        delivered.pr = URL
        self.engine.save(delivered)
        self.tools.pr, self.tools.behind = {"isDraft": False}, 1
        self.assertNotEqual(self.tools.head(self.root), SEEN)
        run = self.engine.start("repo", "conflict-9", self.root, "main", load("fix-conflict"), self.source, pr=URL, fixing=True, resolving=True)
        (self.engine.store.files(run) / "fix-conflict.md").write_text("Merged.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        return self.engine.advance(run)

    def green(self, run):
        run = self.engine.approve(run)
        self.tools.ci = OnAPr.GREEN
        self.now += CI_SETTLE + 1
        return self.engine.advance(run)

    def ended(self):
        self.assertNotIn(URL, self.engine.store.read(MERGING))
        self.assertIn("started from a commit you didn't see", self.engine.store.read(DROPPED)[URL]["why"])

    def test_m_on_a_fix_at_work_merges_nothing_it_checked_out_unseen(self):
        run = self.at_work()
        gap = {"behind": 1, "base": "b1", "branch": "main", "mergeable": "CONFLICTING"}
        cfg = {"lead": {"act": ["fix", "merge"]}, "repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        with cli_patch("repo_of", return_value=("repo", "9")), cli_patch("begin_fix_conflict", side_effect=AssertionError("the fix is at work")):
            fix_first(self.engine, cfg, URL, SEEN, [], gap, None, "")
        self.assertEqual(self.engine.store.read(MERGING)[URL]["fixing"], "conflict-9")
        self.green(self.engine.store.load("repo", "conflict-9"))
        self.ended()

    def test_a_restart_on_the_old_checkout_keeps_no_go_it_never_saw(self):
        run = self.at_work()
        self.engine.store.write(MERGING, {URL: {"approved": SEEN, "from": SEEN, "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": ""}})
        run = self.engine.start("repo", "conflict-9", self.root, "main", load("fix-conflict"), self.source, restart=True, pr=URL, fixing=True, resolving=True)
        self.assertTrue(run.worktree)
        (self.engine.store.files(run) / "fix-conflict.md").write_text("Merged.\n\nVERDICT: FIXED\n")
        self.tools.statuses[run.agent] = "idle"
        self.green(self.engine.advance(run))
        self.ended()


    def test_a_failed_read_at_the_green_fix_moves_no_go_and_runs_the_ci_step_again(self):
        run = self.at_work()
        self.engine.store.write(MERGING, {URL: {"approved": SEEN, "from": SEEN, "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 0, "run": "", "fixing": "conflict-9", "fixed": ""}})
        self.engine.store.write(UPDATES, {URL: [["x", "b1"]]})

        def fails(url, sha):
            raise ToolError("gh: HTTP 502")

        self.tools.parents = fails
        step = self.engine.approve(run).step
        self.tools.ci = OnAPr.GREEN
        self.now += CI_SETTLE + 1
        run = self.engine.advance(self.engine.store.load("repo", "conflict-9"))
        self.assertEqual((run.status, run.step), ("parked", step))
        self.assertEqual(self.engine.store.read(MERGING)[URL]["fixed"], "")


if __name__ == "__main__":
    unittest.main()
