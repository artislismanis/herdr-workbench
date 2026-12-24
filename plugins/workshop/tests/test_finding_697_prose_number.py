"""A count in the text after a place is not a line."""

import isolation  # noqa: F401
import unittest
from types import SimpleNamespace

import test_pre_existing as base
from workshop.features import pre_existing
from workshop.review import findings
from workshop.tools import Tools


class ProseNumber(base.Repo):
    def test_a_count_after_a_comma_does_not_block(self):
        self.write("pkg/a.py", *"abcdefgh")
        self.base = self.commit()
        self.write("pkg/a.py", *"aBcdefgh")
        engine = SimpleNamespace(tools=Tools(), _judged_from=lambda run: self.base)
        run = SimpleNamespace(worktree=str(self.work), reviewing=False)
        text, _ = pre_existing.checked(engine, run, {}, base.report(base.finding("", body="At pkg/a.py:7, 2 callers read it.")), [])
        self.assertEqual([f["kind"] for f in findings(text)], ["pre-existing"])


if __name__ == "__main__":
    unittest.main()
