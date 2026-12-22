import isolation  # noqa: F401
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import plan_check  # noqa: E402
from test_plan_check import repo  # noqa: E402


class LostLines(unittest.TestCase):
    def test_a_changed_line_of_code_is_never_read_as_a_comment_or_missed(self):
        code = "x = 'a'\r\r\r\ndef f():\n    return 1\n\ndef g():\n    return {0}\n"
        for path, before, after in (
            ("tool", "#!/bin/sh\necho 1\n", "#!/usr/bin/env bash\necho 1\n"),
            ("a.js", "/* a */ window.x = 1;\n", "/* a */ window.x = 2;\n"),
            ("a.css", "* { margin: 0 }\n", "* { margin: 1px }\n"),
            ("a.py", code.format(1), code.format(2)),
        ):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as folder:
                repo(Path(folder), {path: before}, {path: after})
                found = plan_check.changed(Path(folder), "main")
                self.assertTrue({path, f"{path}#g"} & set(found), found)
