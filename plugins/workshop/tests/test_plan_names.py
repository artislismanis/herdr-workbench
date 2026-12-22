import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import workstreams  # noqa: E402
from workshop.engine_base import shared  # noqa: E402
from workshop.store import Run  # noqa: E402
from fakes import Case  # noqa: E402


class Sharing(unittest.TestCase):
    def test_two_lists_share_only_where_one_name_holds_the_other(self):
        for ours, theirs, both in (
            ("src/a.py#one", "src/a.py#two", ""),
            ("src/a.py#one", "src/a.py#one", "src/a.py#one"),
            ("src/a.py#Store", "src/a.py#Store.event", "src/a.py#Store.event"),
            ("src/a.py#Store", "src/a.py#Storeroom", ""),
            ("docs/x.md#answering", "docs/x.md#reviewing-a-pr", ""),
            ("events.py#EVENTS.parked", "events.py#EVENTS.board_ask", ""),
            ("events.py#EVENTS", "events.py#EVENTS.parked", "events.py#EVENTS.parked"),
            ("src/a.py", "src/a.py#one", "src/a.py#one"),
            ("src/", "src/a.py#one", "src/a.py#one"),
            ("src/a.py#one", "src/b.py#one", ""),
            ("a.sh#one", "a.sh#two", ""),
            ("a.sh#outer", "a.sh#outer.inner", "a.sh#outer.inner"),
            ("a.go#one", "a.go#two", "a.go"),
            ("web/a.ts#one", "web/a.ts", "web/a.ts"),
            ("c#/a.py#one", "c#/a.py#two", ""),
        ):
            with self.subTest(ours=ours, theirs=theirs):
                self.assertEqual((shared([ours], [theirs]), shared([theirs], [ours])), (both, both))


class Holding(Case):
    def tasks_ends(self, planned, **other):
        self.engine.store.save(Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=["src/a.py#one"], files_at=500.0, begun=500.0, **other))
        return self.finish_agent(self.start(), "ws-fd420d-de-1", "tasks", f"FILES: {planned}\nVERDICT: READY\n")

    def test_another_function_of_one_file_goes_straight_on(self):
        self.assertEqual(self.tasks_ends("src/a.py#two").reason, "")

    def test_the_same_function_waits_and_is_named(self):
        self.assertEqual(self.tasks_ends("src/a.py#one").reason, "Waits for DE-0, which plans to change `src/a.py#one` too, until its PR opens.")

    def test_a_list_from_a_design_talk_holds_the_whole_file(self):
        workstreams.keep_one(self.engine.store, "repo", "DE-0", ["src/a.py"])
        self.assertIn("`src/a.py#two`", self.tasks_ends("src/a.py#two").reason)

    def test_a_priority_run_holds_only_the_part_it_names(self):
        self.source.labels = lambda key: ["priority"] if key == "DE-0" else []
        self.assertEqual(self.tasks_ends("src/a.py#two", files_due=True).reason, "")
