import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import all_shared  # noqa: E402
from workshop.features import plan_check  # noqa: E402
from test_plan_check import repo  # noqa: E402

OLD = "class Run:\n    @cached\n    class Old:\n        a = 1\n"
NEW = "class Run:\n    @cached\n    def new(self):\n        pass\n\n    class Old:\n        a = 1\n"
CASES = (
    (OLD, NEW + "        b = 2\n"),
    (OLD, NEW + "\n        def f(self):\n            pass\n"),
    ("class Run:\n    class Old:\n        a = 1\n        b = 2\n", "class Run:\n    class Old:\n        a = 1\n        c = 3\n\n    def new(self):\n        b = 2\n"),
)


class AMarkHidesTheOldClass(unittest.TestCase):
    def test_a_marked_part_in_a_class_does_not_hide_what_a_new_method_took_from_it(self):
        for before, after in CASES:
            with self.subTest(after=after), tempfile.TemporaryDirectory() as folder:
                repo(Path(folder), {"s.py": before}, {"s.py": after})
                found = plan_check.changed(Path(folder), "main")
                for theirs in ("s.py#Run", "s.py#Run.Old"):
                    self.assertIn(False, all_shared([theirs], found).values(), (theirs, found))
