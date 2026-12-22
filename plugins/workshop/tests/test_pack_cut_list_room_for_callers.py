import isolation  # noqa: F401
import unittest

from test_pack import pack

SOURCE = [f"src/{'a' * 40}/part{n}.py" for n in range(8)]
CALLERS = [f"lib/{'b' * 40}/use{n}.py" for n in range(3)]


class RoomForCallers(unittest.TestCase):
    def test_fewer_source_names_come_before_a_dropped_line(self):
        cut = [pack.Block(label, path, "x") for label in ("diff of", "changed functions") for path in SOURCE]
        cut += [pack.Block(f"callers of `f{n}`", path, "x") for n in range(8) for path in CALLERS]
        said = pack.cut_list(cut)
        for n in range(8):
            self.assertIn(f"- callers of `f{n}`:", said)
        self.assertLessEqual(len(said), pack.CUT_ROOM)


if __name__ == "__main__":
    unittest.main()
