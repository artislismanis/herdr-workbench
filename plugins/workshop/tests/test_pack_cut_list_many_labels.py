import isolation  # noqa: F401
import unittest

from test_pack import pack

SOURCE = [f"plugins/workshop/workshop/part{n}.py" for n in range(8)]


class ManyLabels(unittest.TestCase):
    def test_many_callee_names_leave_the_source_files_on_their_lines(self):
        cut = [pack.Block(label, path, "x") for label in ("diff of", "changed functions") for path in SOURCE]
        cut += [pack.Block(f"callees named `helper{n}`", "lib/a.py", "x") for n in range(80)]
        said = pack.cut_list(cut)
        for label in ("diff of", "changed functions"):
            line = next(line for line in said.split("\n") if line.startswith(f"- {label}:") and ", in " in line)
            for path in SOURCE:
                self.assertIn(f"`{path}`", line, label)
        self.assertLessEqual(len(said), pack.CUT_ROOM)


if __name__ == "__main__":
    unittest.main()
