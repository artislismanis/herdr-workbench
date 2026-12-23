"""Where putting the files back fails too, the person keeps the first stop's full reason."""

import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_engine_proof_hidden import Hidden  # noqa: E402
from workshop.shell import ToolError  # noqa: E402


class Overwritten(Hidden):
    def test_the_first_full_reason_is_kept(self):
        run = self.to_proof()
        with (
            mock.patch.object(self.tools, "proof_snapshot", return_value="other"),
            mock.patch.object(self.tools, "touched", return_value=["src/app.py"]),
            mock.patch.object(self.tools, "unlay", side_effect=ToolError("git checkout failed: tests/test_lock.py")),
        ):
            run = self.ran(run, "hidden-0", 0)
        self.assertEqual(run.status, "parked")
        kept = self.file("hidden-tests/stop-reason.md")
        self.assertIn("git checkout failed: tests/test_lock.py", kept)
        self.assertIn("src/app.py", kept)


if __name__ == "__main__":
    unittest.main()
