import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import plan_check  # noqa: E402
from test_plan_check import repo  # noqa: E402

BRANCHES = "".join(f"        elif x == {i}:\n            pass\n" for i in range(1, 700))
MEMBERS = (
    f"    def old(self, x):\n        if x == 0:\n            pass\n{BRANCHES}",
    f"    def old(self):\n        return {' + '.join(['a'] * 1500)}\n",
)


class ALongMember(unittest.TestCase):
    def test_a_long_member_does_not_stop_the_read_of_a_new_method(self):
        for member in MEMBERS:
            before = f"class Run:\n{member}"
            with self.subTest(member=member[:60]), tempfile.TemporaryDirectory() as folder:
                repo(Path(folder), {"s.py": before}, {"s.py": f"{before}\n    def new(self):\n        pass\n"})
                self.assertIn(plan_check.changed(Path(folder), "main"), (["s.py#Run.new+"], ["s.py#Run"]))
