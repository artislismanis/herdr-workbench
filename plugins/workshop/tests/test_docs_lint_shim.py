"""tests/docs-lint.bats has to run where `uv` is a mise shim, which finds its tool through HOME."""

import isolation  # noqa: F401
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

# As a mise shim does: no tool is known unless mise's data folder, by default under HOME, has it.
SHIM = """#!/bin/sh
if [ ! -e "${{MISE_DATA_DIR:-$HOME/.local/share/mise}}/installed" ]; then
  echo "mise ERROR uv is not a valid shim." >&2
  exit 1
fi
HOME='{home}' exec '{uv}' "$@"
"""
# `mise which uv` prints the tool behind the shim, under the same condition.
MISE = """#!/bin/sh
[ -e "${{MISE_DATA_DIR:-$HOME/.local/share/mise}}/installed" ] && [ "$1 $2" = "which uv" ] || exit 1
echo '{uv}'
"""


@unittest.skipUnless(shutil.which("uv") and shutil.which("bats"), "needs uv and bats")
class DocsLintShim(unittest.TestCase):
    def test_the_bats_cases_pass_where_uv_is_a_mise_shim(self):
        real = isolation.REAL_ENV["HOME"]
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "home" / ".local" / "share" / "mise"
            shims = data / "shims"
            shims.mkdir(parents=True)
            (data / "installed").touch()
            for name, text in (("uv", SHIM), ("mise", MISE)):
                (shims / name).write_text(text.format(home=real, uv=shutil.which("uv")))
                (shims / name).chmod(0o755)
            env = {k: v for k, v in os.environ.items() if not k.startswith(("DOCS_LINT_", "BATS_", "MISE_", "__MISE"))}
            env |= {
                "HOME": str(Path(tmp) / "home"),
                "PATH": f"{shims}:/usr/local/bin:/usr/bin:/bin",
                "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR", f"{real}/.cache/uv"),
                "UV_PYTHON_INSTALL_DIR": os.environ.get("UV_PYTHON_INSTALL_DIR", f"{real}/.local/share/uv/python"),
            }
            done = subprocess.run(["bats", "--print-output-on-failure", "tests/docs-lint.bats"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("# skip", done.stdout)


if __name__ == "__main__":
    unittest.main()
