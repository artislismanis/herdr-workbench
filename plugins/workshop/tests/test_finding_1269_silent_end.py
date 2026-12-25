"""A go that ends unmerged after its command returned says why on the board."""

import isolation  # noqa: F401
import json
import unittest

from workshop.merging import merge_listed
from workshop.tools import ToolError
from test_merge_wait import URL, Waits


class SilentEnd(Waits):
    def test_a_pr_closed_during_the_wait_says_why(self):
        self.go()
        self.tools.pr["state"] = "CLOSED"
        self.background()
        self.assertEqual((self.merged, self.saved()), ([], None))
        self.assertTrue(self.notice(), "the go ended and the board says nothing")

    def test_a_listed_draft_pushed_to_after_it_was_asked_again_says_why(self):
        lister = self.engine.start("repo", "DE-0", self.root, "main", self.draft(), self.source)
        folder = self.engine.store.files(lister)
        (folder / "merges.md").write_text(f"{URL}\n", encoding="utf-8")
        (folder / "merge-heads.json").write_text(json.dumps({URL: "a1", "reasked": True}), encoding="utf-8")
        self.engine.answer, self.tools.approve = lambda *args, **kwargs: None, lambda url, body: None
        self.assertIn("Waiting on checks", merge_listed(self.engine, self.cfg, lister))
        self.tools.ci_head = "b2"
        self.background()
        self.assertEqual((self.merged, self.saved()), ([], None))
        self.assertTrue(self.notice(), "the go ended and the board says nothing")

    def test_a_listed_pr_closed_during_the_wait_says_why(self):
        self.lister()
        self.tools.pr["state"] = "CLOSED"

        def refused(*args):
            raise ToolError("Pull request is closed")

        self.tools.merge = refused
        self.background()
        self.assertEqual((self.merged, self.saved()), ([], None))
        self.assertTrue(self.notice(), "the go ended and the board says nothing")

    def draft(self):
        from fakes import to_draft

        return to_draft()


if __name__ == "__main__":
    unittest.main()
