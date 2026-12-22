import isolation  # noqa: F401
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop import scanners

# Like ruff 0.17.6: a file that isn't UTF-8 gets a warning on stderr, an empty list and exit 0.
UVX = """
import json, os, sys
found = []
for name in sys.argv[sys.argv.index("--") + 1:] if sys.argv[2].startswith("ruff@") else []:
    try:
        text = open(name, encoding="utf-8").read()
    except UnicodeDecodeError:
        print(f"warning: Failed to lint {name}: stream did not contain valid UTF-8", file=sys.stderr)
        continue
    if "shell=True" in text:
        found.append({"filename": os.path.abspath(name), "location": {"row": 4}, "code": "S602"})
print(json.dumps(found))
"""


class UnreadFile(unittest.TestCase):
    def test_a_file_ruff_cannot_read_is_never_called_clean(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        work, bin = root / "work", root / "bin"
        work.mkdir()
        bin.mkdir()
        (bin / "uvx").write_text(f"#!{sys.executable}\n{UVX}")
        (bin / "uvx").chmod(0o755)
        (work / "a.py").write_bytes(b"# -*- coding: latin-1 -*-\n# caf\xe9\nimport subprocess\nsubprocess.call(input(), shell=True)\n")
        with mock.patch.dict(os.environ, {"PATH": str(bin)}):
            self.assertNotIn("`ruff` found nothing", scanners.scan(work, ["a.py"]))


if __name__ == "__main__":
    unittest.main()
