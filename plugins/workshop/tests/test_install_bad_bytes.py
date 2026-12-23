import isolation  # noqa: F401
import unittest

from test_updates import Clone
from workshop.shell import ToolError


class BadBytes(Clone):
    def test_a_failed_install_that_prints_a_bad_byte_still_goes_back(self):
        (self.origin / "install.sh").write_text("#!/bin/sh\nprintf 'broke \\377\\n'\nexit 1\n")
        self.git(self.origin, "add", "install.sh")
        self.merge("Bad bytes")
        with self.assertRaisesRegex(ToolError, "Went back to"):
            self.update()
        self.assertEqual(self.head(self.clone), self.first)


if __name__ == "__main__":
    unittest.main()
