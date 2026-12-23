import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.engine_base import all_shared  # noqa: E402
from workshop.features import plan_check  # noqa: E402
from test_plan_check import repo  # noqa: E402

CASES = (
    ("class Run:\n    @cached\n    def old(self):\n        return 1\n", "class Run:\n    @cached\n    def new(self):\n        return 2\n\n    def old(self):\n        return 1\n"),
    ("class Run:\n    def old(self):\n        a()\n        b()\n", "class Run:\n    def old(self):\n        a()\n\n    def new(self):\n        b()\n"),
)


class TakenFromAnOldMethod(unittest.TestCase):
    def test_a_new_method_that_takes_from_an_old_one_still_holds_its_class(self):
        for before, after in CASES:
            with self.subTest(after=after), tempfile.TemporaryDirectory() as folder:
                repo(Path(folder), {"s.py": before}, {"s.py": after})
                found = plan_check.changed(Path(folder), "main")
                self.assertIn(False, all_shared(["s.py#Run"], found).values(), found)
