import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import workstreams  # noqa: E402
from workshop.engine_base import all_shared, listed, owned_files, shared  # noqa: E402
from workshop.store import Run  # noqa: E402
from fakes import Case  # noqa: E402
from test_plan_check import repo  # noqa: E402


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


class Adding(unittest.TestCase):
    def test_what_they_only_add_holds_nothing_that_names_its_class_or_dict(self):
        for ours, theirs, found in (
            (["s.py#Run"], ["s.py#Run.a+"], {"s.py#Run.a": True}),
            (["s.py#Run.b+"], ["s.py#Run.a+"], {}),
            (["s.py#Run.a+"], ["s.py#Run.a+"], {"s.py#Run.a": False}),
            (["s.py#Run.a"], ["s.py#Run.a+"], {"s.py#Run.a": False}),
            (["s.py#Run.a+"], ["s.py#Run"], {"s.py#Run": False}),
            (["s.py#Run.a+"], ["s.py"], {"s.py#Run": False}),
            (["s.py#Run"], ["s.py#Run", "s.py#Run.a+"], {"s.py#Run": False, "s.py#Run.a": True}),
            (["s.py"], ["s.py#Run.a+"], {"s.py#Run.a": False}),
            (["src/"], ["src/s.py#Run.a+"], {"src/s.py#Run.a": False}),
            (["s.py", "s.py#Run"], ["s.py#Run.a+"], {"s.py#Run.a": False}),
        ):
            with self.subTest(ours=ours, theirs=theirs):
                self.assertEqual(all_shared(ours, theirs), found)

    def test_the_first_thing_shared_is_never_what_they_add_where_there_is_more(self):
        self.assertEqual(shared(["s.py", "t.py"], ["s.py#Run.a+", "s.py#one", "t.py"]), "s.py#one")


class AfterAPart(unittest.TestCase):
    def test_a_word_after_a_part_that_is_no_clear_path_holds_the_file(self):
        for line in (
            "src/a.py#two, one",
            "src/a.py#two, #one",
            "src/a.py#two #one",
            "`src/a.py`#one",
            "src/a.py#two, three, one",
            "src/a.py#two (and one)",
            'src/a.py#two, EVENTS["x"]',
            "src/a.py#two src/a.py:one",
        ):
            with self.subTest(line=line):
                self.assertTrue(shared(listed([line]), ["src/a.py#one"]))

    def test_a_clear_path_after_a_part_leaves_it_a_part(self):
        for line in ("src/a.py#two src/b.py", "src/a.py#two, src/b.go", "src/a.py#two src/a.py#Board.draw", "`src/a.py#two`, `docs/`"):
            with self.subTest(line=line):
                self.assertEqual(shared(listed([line]), ["src/a.py#one"]), "")

    def test_a_doubtful_word_stays_on_the_list(self):
        self.assertEqual(listed(["src/a.py#two Makefile"]), ["src/a.py", "Makefile"])

    def test_the_mark_of_a_new_field_stays_on_a_well_formed_part_alone(self):
        self.assertEqual(listed(["`s.py#Run.a+`, s.py#+ s.py#Run.b++ s.go#Run.c+ d+/e+"]), ["s.py#Run.a+", "s.py", "s.py", "s.go", "d+/e+"])

    def test_brackets_before_the_mark_are_dropped_and_any_others_hold_the_file(self):
        self.assertEqual(listed(["`s.py#Run.f()+`, s.py#Run.f() s.py#Run.f(x)+ s.py#Run.f()() s.py#()+ s.go#Run.f()+"]), ["s.py#Run.f+", *["s.py"] * 4, "s.go"])

    def test_a_quoted_key_with_no_folder_keeps_its_file(self):
        for name in ("a.py", "a.go"):
            with self.subTest(name=name):
                self.assertEqual(listed([f'{name}#EVENTS["x"] b.py']), [name, "b.py"])


FILES = {"src/a.py": "def one():\n    pass\n\n\ndef two():\n    pass\n\n\nclass Board:\n    def draw(self):\n        pass\n\n\nEVENTS = {\"x\": 1}\n", "docs/x.md": "## Answering\n", "long.py": "if a:\n    pass\n" + "elif a:\n    pass\n" * 6000}


class CheckedNames(Case):
    def waits(self, theirs, planned):
        self.engine.store.save(Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=[theirs], files_at=500.0, begun=500.0))
        run = self.start()
        for path in FILES:
            (Path(run.worktree) / path).parent.mkdir(parents=True, exist_ok=True)
        repo(Path(run.worktree), FILES, FILES)
        return self.finish_agent(run, "ws-fd420d-de-1", "tasks", f"FILES: {planned}\nVERDICT: READY\n").reason

    def holds(self, theirs, planned):
        self.assertIn("Waits for DE-0", self.waits(theirs, planned))

    def test_a_name_with_brackets_after_it_holds_the_file(self):
        self.holds("src/a.py#one", "src/a.py#one()")

    def test_an_empty_name_holds_the_file(self):
        self.holds("src/a.py#one", "src/a.py#")

    def test_names_joined_by_a_comma_hold_the_file(self):
        self.holds("src/a.py#one", "src/a.py#two,one")

    def test_a_name_after_a_space_holds_the_file(self):
        self.holds("src/a.py#one", "src/a.py#two, one")

    def test_a_method_without_its_class_holds_the_file(self):
        self.holds("src/a.py#Board.draw", "src/a.py#draw")

    def test_a_heading_in_another_case_holds_the_file(self):
        self.holds("docs/x.md#answering", "docs/x.md#Answering")

    def test_a_name_that_reads_as_a_glob_holds_the_file(self):
        self.holds("src/a.py#one", 'src/a.py#EVENTS["x"]')

    def test_a_file_too_long_to_parse_is_held_whole(self):
        self.holds("long.py#one", "long.py#two")

    def test_names_that_are_in_the_file_still_go_on(self):
        self.assertEqual(self.waits("src/a.py#one", "src/a.py#two src/a.py#Board.draw src/a.py#EVENTS.x"), "")

    def test_plans_that_mark_what_they_add_to_one_class_or_dict_go_on_unless_the_name_is_the_same(self):
        code = "class Run:\n    a: int = 0\n\n    def f(self):\n        pass\n\n\nEVENTS = {\n    \"x\": 1,\n}\n\n\ndef one():\n    pass\n"
        for theirs, ours, shares in (
            ("s.py#Run.b+", "s.py#Run.c+", ""),
            ("s.py#Run.b+", "s.py#Run", ""),
            ("s.py#EVENTS.y+", "s.py#EVENTS.z+", ""),
            ("s.py#EVENTS.y+", "s.py#EVENTS.x", ""),
            ("s.py#Run.b+", "s.py#Run.b+", "s.py#Run.b"),
            ("s.py#EVENTS.y+", "s.py#EVENTS.y+", "s.py#EVENTS.y"),
            ("s.py#Run", "s.py#Run.b+", "s.py#Run"),
            ("s.py#EVENTS", "s.py#EVENTS.y+", "s.py#EVENTS"),
            ("s.py#Run.b+ s.py#one", "s.py#Run s.py#one", "s.py#one"),
            ("s.py#Run.b", "s.py#Run", "s.py#Run"),
            ("s.py#Run.g", "s.py#Run.f", "s.py#Run.f"),
            ("s.py#EVENTS.y", "s.py#EVENTS.x", "s.py#EVENTS.x"),
            ("s.py#one", "s.py#Run.b", "s.py#one"),
            ("s.py#EVENTS.x+", "s.py#EVENTS", "s.py#EVENTS.x"),
            ("s.py#Run.f+", "s.py#Run", "s.py#Run.f"),
            ("s.py#Run.g()+", "s.py#Run.f", ""),
            ("s.py#Run.g()+", "s.py#Run.h()+", ""),
            ("s.py#Run.g()+", "s.py#Run", ""),
            ("s.py#Run", "s.py#Run.g()+", "s.py#Run"),
            ("s.py#Run.g()+", "s.py#Run.g()+", "s.py#Run.g"),
            ("s.py#Run.g()+", "s.py#Run.g+", "s.py#Run.g"),
            ("s.py#Run.g+", "s.py#Run.g()+", "s.py#Run.g"),
            ("s.py#Run.f()+", "s.py#Run", "s.py#Run.f"),
            ("s.py#Run.f()+", "s.py#Run.f", "s.py#Run.f"),
            ("s.py#Run.g()", "s.py#Run.f", "s.py#Run.f"),
            ("s.py#two()+", "s.py#one", "s.py#one"),
            ("s.py#Run.a+", "s.py#one", "s.py#one"),
            ("s.py#one.b+", "s.py#Run", "s.py#Run"),
            ("s.py#Gone.b+", "s.py#Run", "s.py#Run"),
            ("s.py#Run.b.c+", "s.py#one", "s.py#one"),
            ("s.py#two+", "s.py#one", "s.py#one"),
            ("s.py#Run.b++", "s.py#one", "s.py#one"),
        ):
            with self.subTest(theirs=theirs, ours=ours):
                run = self.start()
                work = Path(run.worktree)
                repo(work, {"s.py": code}, {"s.py": code})
                self.engine.store.save(Run("repo", "DE-0", "/x", "main", {"name": "ticket", "steps": []}, files_planned=self.tools.planned_parts(work, listed([theirs])), files_at=500.0, begun=500.0))
                run = self.finish_agent(run, "ws-fd420d-de-1", "tasks", f"FILES: {ours}\nVERDICT: READY\n")
                self.engine.store.path("repo", "DE-1").unlink()
                self.assertEqual(run.reason, shares and f"Waits for DE-0, which plans to change `{shares}` too, until its PR opens.")

    def test_a_reader_that_fails_holds_the_file_and_is_logged(self):
        def fails(work, planned):
            raise MemoryError

        self.tools.planned_parts = fails
        self.holds("src/a.py#one", "src/a.py#two")
        self.assertIn("check_failed", [e["type"] for e in self.engine.store.history()])

    def test_a_talk_list_means_whole_files(self):
        workstreams.keep_one(self.engine.store, "repo", "DE-0", ["src/a.py#draw"])
        self.holds("src/b.py", "src/a.py#two")


class Owned(unittest.TestCase):
    def test_an_owns_line_means_whole_files(self):
        self.assertEqual(owned_files([" 1 src/a.py#draw", " 2 src/a.py#two,one"], 2), {1: ["src/a.py"], 2: ["src/a.py", "one"]})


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
