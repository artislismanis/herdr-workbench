"""An undo saves and takes out a `work-item.json` made since the move, as it does any other state file, so the next move isn't stopped by it."""

import isolation  # noqa: F401
import unittest

import test_move_state as base

NEW, OLD = "runs/shop--K-9/work-item.json", "runs/shop--K-9/ticket.json"


class WorkItemMadeSince(base.State):
    def run_2(self, key):
        self.write(f"runs/shop--{key}.json", {"format": 2, "repo": "shop", "key": key, "state": "working"})

    def undone(self):
        """A move, a run begun after it, and an undo."""
        self.run_2("K-1")
        self.apply()
        self.write("runs/shop--K-9.json", {"format": 3, "repo": "shop", "key": "K-9", "state": "working"})
        self.write(NEW, {"title": "since"})
        code, out = self.main("--undo", str(self.backup()), "--apply")
        self.assertEqual(code, 0, out)

    def test_an_undo_saves_it_and_takes_it_out(self):
        self.undone()
        self.assertFalse((self.root / NEW).exists())
        self.assertEqual([path.read_text() for path in self.root.glob(f"after-move-*/{NEW}")], ['{\n  "title": "since"\n}'])

    def test_the_next_move_isnt_stopped_by_it(self):
        self.undone()
        self.run_2("K-9")  # the old workshop begins the run again
        self.write(OLD, {"title": "again"})
        self.apply()
        self.assertEqual(self.read(NEW), {"title": "again"})


if __name__ == "__main__":
    unittest.main()
