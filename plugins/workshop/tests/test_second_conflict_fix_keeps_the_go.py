import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import DROPPED, MERGING  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from fakes import Case  # noqa: E402

URL = "https://github.com/o/r/pull/9"


class SecondConflictFix(Case):
    """With `merge` in `[lead] act`, your go lasts through workshop's conflict fix, the second on a PR as well as the first."""

    def test_a_restarted_conflict_fix_keeps_the_go(self):
        self.engine.acts = frozenset({"merge"})
        run = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        run.pr = URL
        self.engine.save(run)
        first = self.engine.start("repo", "conflict-9", self.root, "main", load("fix-conflict"), self.source, pr=URL, fixing=True, resolving=True)
        first.status = "done"  # the first conflict fix pushed and passed its checks
        self.engine.save(first)
        fixed = self.tools.head(self.root)  # where the first fix moved the go
        self.engine.store.write(MERGING, {URL: {"approved": "a1", "from": fixed, "base": "b1", "branch": "main", "checks": ["ci"], "since": self.now, "rounds": 1, "run": "", "fixing": "conflict-9", "fixed": fixed, "ready": True}})
        self.engine.start("repo", "conflict-9", self.root, "main", load("fix-conflict"), self.source, restart=True, pr=URL, fixing=True, resolving=True)
        self.assertEqual(self.engine.store.read(MERGING).get(URL, {}).get("fixing"), "conflict-9")
        self.assertNotIn(URL, self.engine.store.read(DROPPED))


if __name__ == "__main__":
    unittest.main()
