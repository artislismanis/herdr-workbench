"""The line for a top item whose run is past its last step reads as a whole sentence."""

import isolation  # noqa: F401
import unittest

from test_focus import PR, World


class TopDone(World):
    def test_a_finished_run_leaves_no_dangling_at(self):
        self.top(status="done", step=99, pr=PR)
        said = self.said("top")
        self.assertNotRegex(said, r"\bat\s*$")


if __name__ == "__main__":
    unittest.main()
