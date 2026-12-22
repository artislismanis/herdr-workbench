"""A PR level with its base gets nothing from an update, so an unread merge must not end your go."""

import isolation  # noqa: F401
from test_basewatch import CFG, ONE, TWO, Base
from workshop.shell import ToolError

from cli_patch import cli_patch
from workshop.basewatch import LAG
from workshop.engine_base import BASES
from workshop.merging import finish_merges


class LevelPr(Base):
    def goes_then_waits(self):
        tools = self.engine.tools
        self.engine.store.write(BASES, {ONE: {"repo": "r", "slug": "o/r", "branch": "main", "commit": "", "files": None, "at": self.now, "red": [], "done": False}})
        tools.pr_state.side_effect = lambda url: {"state": "MERGED" if url in self.merged else "OPEN", "isDraft": False, "baseRefName": "main", "mergeCommit": None}
        tools.against_base.side_effect = lambda url, head: {"behind": 0, "base": "base", "branch": "main", "mergeable": "MERGEABLE", "files": ["b.py"], "theirs": None}
        try:
            self.merge(TWO)
        except ToolError as failed:
            self.fail(f"the go ended: {failed}")
        self.now += LAG
        with cli_patch("repo_of", return_value=("r", "2")):
            finish_merges(self.engine, CFG)
        self.assertEqual(self.merged, [TWO])

    def test_where_github_takes_the_update_and_makes_no_commit(self):
        self.goes_then_waits()

    def test_where_github_refuses_the_update(self):
        self.engine.tools.update_branch.side_effect = ToolError("There are no new commits on the base branch. (HTTP 422)")
        self.goes_then_waits()
