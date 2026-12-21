import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import MERGING  # noqa: E402
from workshop.merging import fix_first  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from cli_patch import cli_patch  # noqa: E402
from fakes import Case  # noqa: E402

URL = "https://github.com/o/r/pull/9"


class FreshGo(Case):
    """M on a conflicting PR starts the fix. The fix must start from the commit M was given, as with a go carried to a fix."""

    def test_m_on_a_conflict_ends_the_go_where_the_fix_starts_from_a_commit_you_didnt_see(self):
        self.engine.acts = frozenset({"fix", "merge"})
        delivered = self.finish_agent(self.to_verify(), "ws-fd420d-de-1-ai-review-1", "ai-review", "VERDICT: PASS\n")
        delivered.pr = URL
        self.engine.save(delivered)
        self.tools.pr, self.tools.behind = {"isDraft": False}, 1
        seen = "a1"  # what M read. The checkout holds another commit, pushed in between
        self.assertNotEqual(self.tools.head(self.root), seen)

        def begin(engine, cfg, url):
            return engine.start("repo", "conflict-9", self.root, "main", load("fix-conflict"), self.source, pr=URL, fixing=True, resolving=True)

        gap = {"behind": 1, "base": "b1", "branch": "main", "mergeable": "CONFLICTING"}
        cfg = {"lead": {"act": ["fix", "merge"]}, "repos": {"repo": {"merge": "admin", "path": str(self.root)}}}
        with cli_patch("repo_of", return_value=("repo", "9")), cli_patch("begin_fix_conflict", side_effect=begin):
            fix_first(self.engine, cfg, URL, seen, [], gap, None, "")
        self.assertNotIn(URL, self.engine.store.read(MERGING))


if __name__ == "__main__":
    unittest.main()
