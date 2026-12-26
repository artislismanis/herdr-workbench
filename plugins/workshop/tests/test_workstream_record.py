"""The record of a workstream keeps its old names on disk. See docs/reference/run-files.md, The names in the saved files."""

import isolation  # noqa: F401
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

import test_work_item_names as old  # noqa: E402
from board_fakes import run as made  # noqa: E402
from test_saved_names import rows  # noqa: E402
from workshop import reconcile, workstreams  # noqa: E402
from workshop.store import Store, write_json  # noqa: E402

RECORD = f"{workstreams.FOLDER}/r--7/record.json"
FIXED = json.dumps({
    "log": [{"ticket": "r/7", "pr": "https://example.test/pr/1", "kind": "interface", "text": "The ticket é.", "at": "2026-12-25T10:00:00Z"}, {"kind": "scope", "text": "No work item."}],
    "design": "The design.",
    "withheld": False,
    "older": ["The first design."],
    "tickets": [{"ticket": "r/7", "after": "", "owns": ["a.py"]}, {"ticket": "r/8", "after": "r/7", "unknown": {"ticket": 1}}],
    "lead": {"on": True, "max_usd": 5.0, "seen": ["m1"]},
    "budget": 1,
}, indent=2)
CARD = {"id": 1, "workstream": "r--7", "sibling": "r/8", "landed": "r/7", "how": "merged", "pr": "https://example.test/pr/1", "entry": 0, "quote": "Call it.", "change": "Call the other.", "state": "pending"}
STATE = json.dumps({"since": "2026-12-25T10:00:00Z", "looked": ["r/7"], "after": 0, "tries": {}, "cards": [CARD]}, indent=2)


class Record(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name))
        self.path = self.store.root / RECORD
        self.path.parent.mkdir(parents=True)
        self.random = random.Random(1299)

    def saved(self, name="r--7"):
        return json.loads((self.store.root / workstreams.FOLDER / name / "record.json").read_text(encoding="utf-8"))

    def test_a_record_and_the_state_of_the_pass_keep_their_bytes(self):
        for name, text in ((RECORD, FIXED), (reconcile.STATE, STATE)):
            with self.subTest(name=name):
                (self.store.root / name).write_text(text, encoding="utf-8")
                self.store.write(name, self.store.read(name))
                self.assertEqual((self.store.root / name).read_text(encoding="utf-8"), text)

    def test_a_change_to_a_saved_record_keeps_its_other_bytes(self):
        self.path.write_text(FIXED, encoding="utf-8")
        workstreams.set_lead(self.store, "r--7", max_usd=7.0)
        self.assertEqual(self.path.read_text(encoding="utf-8"), FIXED.replace("5.0", "7.0"))

    def test_each_writer_of_a_record_saves_the_old_names(self):
        workstreams.split(self.store, "r", [("7", ""), ("8", "7")], "The design.", {"8": ["a.py"]})
        workstreams.append(self.store, "r--7", [{"work_item": "r/7", "kind": "order", "text": "Moved."}])
        workstreams.set_lead(self.store, "r--7", on=True)
        self.store.save(made("8"))
        workstreams.stacked(self.store, made("9", below="8"))
        found = self.saved()
        self.assertEqual(found["tickets"], [{"ticket": "r/7", "after": ""}, {"ticket": "r/8", "after": "r/7", "owns": ["a.py"]}, {"ticket": "r/9", "after": "r/8"}])
        self.assertEqual((found["log"], found["lead"]), ([{"ticket": "r/7", "kind": "order", "text": "Moved."}], {"on": True}))
        self.assertNotIn("work_item", self.path.read_text(encoding="utf-8"))

    def some(self, item, listed):
        """A record in the given names. Some lack a name, and each has one the table doesn't know."""
        refs = [f"r/{n}" for n in range(7, 11)]
        pick = lambda: self.random.choice(refs)  # noqa: E731
        items = [{item: ref, "after": self.random.choice(("", pick())), "owns": self.random.choice(([], ["a.py"])), "unknown": {"é": [1, None]}} for ref in self.random.sample(refs, self.random.randint(0, 4))]
        log = [{item: pick(), "kind": "interface", "text": self.random.choice(("ticket", "work_items", "é"))} for _ in range(self.random.randint(0, 3))]
        for one in [*items, *log]:
            if self.random.random() < 0.3:
                del one[self.random.choice(list(one))]
        found = {"design": "é", "log": log, listed: items, "older": ["tickets"], "unknown": {"tickets": 1}}
        if self.random.random() < 0.2:
            del found[self.random.choice(list(found))]
        return found

    def test_a_record_comes_back_the_same_after_a_write_and_a_read(self):
        for _ in range(old.ROUNDS):
            record = self.some("work_item", "work_items")
            self.store.write(RECORD, record)
            self.assertEqual(json.dumps(self.store.read(RECORD)), json.dumps(record))
            before = self.path.read_bytes()
            self.store.write(RECORD, self.store.read(RECORD))
            self.assertEqual(self.path.read_bytes(), before)

    def test_a_record_of_the_version_before_gives_the_same_results(self):
        listed = 0
        for _ in range(old.ROUNDS):
            write_json(self.path, self.some("ticket", "tickets"))
            self.assertEqual(workstreams.after(self.store), old.old_after(self.store))
            for key in ("7", "8", "9", "10"):
                (name, new), (was, before) = workstreams.find(self.store, f"r/{key}"), old.old_find(self.store, f"r/{key}")
                self.assertEqual(name, was)
                self.assertEqual(workstreams.below(new, f"r/{key}"), old.old_below(before, f"r/{key}"))
                self.assertEqual(workstreams.planned(self.store, "r", key), old.old_planned(self.store, "r", key))
                listed += bool(name)
        self.assertGreater(listed, old.ROUNDS)

    def test_the_version_before_reads_what_this_one_saves(self):
        workstreams.split(self.store, "r", [("7", ""), ("8", "7")], "The design.", {"8": ["a.py"]})
        with rows():
            record = self.store.read(RECORD)
        self.assertEqual(record, self.saved())
        self.assertEqual((old.old_find(self.store, "r/8"), old.old_below(record, "r/8")), (("r--7", record), ["r/7"]))
        self.assertEqual((old.old_after(self.store), old.old_planned(self.store, "r", "8")), ({"r/7": ["r/8"]}, ["a.py"]))

    def test_the_builder_is_told_that_the_work_item_changed(self):
        self.assertEqual(workstreams.WORK_ITEM_CHANGED, "\n\nThe work item in `{run}/work-item.md` changed since you last read it, as another part of this workstream changed. Read it again before you carry on.")


if __name__ == "__main__":
    unittest.main()
