import isolation  # noqa: F401
import unittest

from test_pack import pack

FOLDER = "src/main/java/com/example/billing/invoicing/application/service"


class LongPaths(unittest.TestCase):
    def test_long_source_paths_leave_the_other_lines_their_names(self):
        cut = [pack.Block(label, f"{FOLDER}/InvoiceSettlementService{n:02}.py", "x") for label in ("diff of", "changed functions") for n in range(12)]
        cut += [pack.Block("callers of `settle`", f"{FOLDER}/Caller.py", "x"), pack.Block("callees named `post`", f"{FOLDER}/Callee.py", "x")]
        said = pack.cut_list(cut)
        self.assertIn("Caller.py`", said)
        self.assertIn("Callee.py`", said)
        self.assertLessEqual(len(said), pack.CUT_ROOM)


if __name__ == "__main__":
    unittest.main()
