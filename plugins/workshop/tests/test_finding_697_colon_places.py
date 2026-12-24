"""A line written as `:7` after a full place is still checked."""

import isolation  # noqa: F401
import unittest
from types import SimpleNamespace

import test_pre_existing as base
from workshop.features import pre_existing
from workshop.review import findings
from workshop.tools import Tools


class ColonPlaces(base.Repo):
    def test_a_colon_place_on_a_changed_line_blocks(self):
        self.write("pkg/a.py", *"abcdefgh")
        self.base = self.commit()
        self.write("pkg/a.py", *"abcdefGh")
        engine = SimpleNamespace(tools=Tools(), _judged_from=lambda run: self.base)
        run = SimpleNamespace(worktree=str(self.work), reviewing=False)
        for body in ("See `pkg/a.py:3`, `:7`.", "See `pkg/a.py:3` and `:7`."):
            with self.subTest(body):
                text, _ = pre_existing.checked(engine, run, {}, base.report(base.finding("", body=body)), [])
                self.assertEqual([f["kind"] for f in findings(text)], ["blocking"])


if __name__ == "__main__":
    unittest.main()
