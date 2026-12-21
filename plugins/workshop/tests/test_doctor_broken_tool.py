import isolation  # noqa: F401
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop.doctor import _tools


class BrokenTool(unittest.TestCase):
    def test_a_tool_that_cannot_start_is_reported_and_does_not_crash_doctor(self):
        with tempfile.TemporaryDirectory() as folder:
            hunk = Path(folder) / "hunk"
            hunk.write_text("#!/nonexistent/interpreter\n")
            hunk.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{folder}:{os.environ['PATH']}"}):
                results = _tools()
        self.assertIn("tool hunk", [r.name for r in results])


if __name__ == "__main__":
    unittest.main()
