"""A count after `lines` is not a line."""

import isolation  # noqa: F401
import unittest
from types import SimpleNamespace

import test_pre_existing as base
from workshop.features import pre_existing
from workshop.review import findings
from workshop.tools import Tools


class LinesCount(base.Repo):
    def test_a_count_after_lines_does_not_block(self):
        self.write("a.py", *"abcdefgh")
        self.base = self.commit()
        self.write("a.py", *"aBcdefgh")
        engine = SimpleNamespace(tools=Tools(), _judged_from=lambda run: self.base)
        run = SimpleNamespace(worktree=str(self.work), reviewing=False)
        text, _ = pre_existing.checked(engine, run, {}, base.report(base.finding("", body="At `a.py` lines 7-8, 2 callers read it.")), [])
        self.assertEqual([f["kind"] for f in findings(text)], ["pre-existing"])


if __name__ == "__main__":
    unittest.main()
