import isolation  # noqa: F401
import contextlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.tools import Tools  # noqa: E402


class RelativeState(unittest.TestCase):
    def test_a_call_finds_its_settings_where_the_state_folder_is_relative(self):
        work = Path(tempfile.mkdtemp())
        stand_in = work / "bin" / "claude"
        stand_in.parent.mkdir()
        stand_in.write_text('''#!/usr/bin/env python3
import json, sys
given = sys.argv[sys.argv.index("--settings") + 1]  # a path, or the settings themselves
if not given.startswith("{"):
    open(given).close()
print(json.dumps({"result": "ok", "usage": {}}))
''')
        stand_in.chmod(0o755)
        with contextlib.chdir(work), mock.patch.dict(os.environ, {"XDG_STATE_HOME": "state", "PATH": f"{stand_in.parent}{os.pathsep}{os.environ['PATH']}"}):
            self.assertEqual(Tools().claude("hi", "haiku", [])["result"], "ok")


if __name__ == "__main__":
    unittest.main()
