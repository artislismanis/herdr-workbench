import isolation  # noqa: F401
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import doctor


class VersionBytes(unittest.TestCase):
    def test_a_version_line_with_bytes_that_are_not_text_warns_and_does_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / "herdr"
            tool.write_text('#!/bin/sh\nprintf "herdr 0.9.5 \\377\\n"\n')
            tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
            with mock.patch.dict(os.environ, {"PATH": f"{tmp}:{os.environ['PATH']}"}):
                result = doctor._versioned("herdr", "0.9.5")
        self.assertTrue(result.ok)


if __name__ == "__main__":
    unittest.main()
