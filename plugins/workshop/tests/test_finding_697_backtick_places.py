"""A number after a place in backticks is checked, or counts as not checked."""

import isolation  # noqa: F401
import unittest
from types import SimpleNamespace

import test_pre_existing as base
from workshop.features import pre_existing
from workshop.tools import Tools


class BacktickPlaces(base.Repo):
    def test_a_changed_line_after_a_place_in_backticks_is_not_read_as_old(self):
        self.write("a.py", *"abcdefghij")
        self.base = self.commit()
        self.write("a.py", *"abcdefghIj")
        engine = SimpleNamespace(tools=Tools(), _judged_from=lambda run: self.base)
        run = SimpleNamespace(worktree=str(self.work), reviewing=False)
        for body in ("See `a.py:3`, 9.", "See `a.py:3` and 9.", "See `a.py:3` to 9.", "See `a.py:3`-9.", "See `a.py:3`, `9`.", "See a.py:3 & 9."):
            with self.subTest(body):
                _, (seen,) = pre_existing.checked(engine, run, {}, base.report(base.finding("", body=body)), [])
                self.assertNotEqual(seen["lines"], "old")


if __name__ == "__main__":
    unittest.main()
