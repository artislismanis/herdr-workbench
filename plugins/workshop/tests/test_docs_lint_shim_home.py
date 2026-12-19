"""test_docs_lint_shim has to pass where `uv` itself is a shim that finds its tool through HOME, though isolation replaces HOME."""

import isolation  # noqa: F401
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent

# The machine's own uv: works only under the HOME it was installed in, then runs the real one.
SHIM = """#!/bin/sh
if [ ! -e "$HOME/.local/share/mise/installed" ]; then
  echo "uv shim: no tool under HOME=$HOME" >&2
  exit 1
fi
HOME='{home}' exec '{uv}' "$@"
"""


@unittest.skipUnless(shutil.which("uv") and shutil.which("bats"), "needs uv and bats")
class DocsLintShimHome(unittest.TestCase):
    def test_the_shim_test_passes_where_uv_is_already_a_shim(self):
        real = isolation.REAL_ENV["HOME"]
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "home" / ".local" / "share" / "mise"
            shims = data / "shims"
            shims.mkdir(parents=True)
            (data / "installed").touch()
            (shims / "uv").write_text(SHIM.format(home=real, uv=shutil.which("uv")))
            (shims / "uv").chmod(0o755)
            env = {k: v for k, v in os.environ.items() if not k.startswith(("DOCS_LINT_", "BATS_", "MISE_", "__MISE"))}
            env |= {
                "HOME": str(Path(tmp) / "home"),
                "PATH": f"{shims}:/usr/local/bin:/usr/bin:/bin",
                "PYTHONPATH": f"{TESTS.parent}:{TESTS}",
                "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR", f"{real}/.cache/uv"),
                "UV_PYTHON_INSTALL_DIR": os.environ.get("UV_PYTHON_INSTALL_DIR", f"{real}/.local/share/uv/python"),
            }
            done = subprocess.run([sys.executable, "-m", "unittest", "test_docs_lint_shim"], cwd=TESTS.parent, env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("skipped", done.stderr)


if __name__ == "__main__":
    unittest.main()
