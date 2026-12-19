import isolation  # noqa: F401
import contextlib
import io
import os
import tempfile
import time
import unittest
from pathlib import Path

import test_isolation
from isolation import DAY, sweep


class SweepDepth(unittest.TestCase):
    def test_a_deep_chain_of_sealed_folders_never_stops_the_sweep(self):
        """sweep() runs on import, so anything it raises fails every test module. The root may go or be named on stderr."""
        test_isolation.Isolation.enforce_modes(self)  # So the modes bind as root too.
        folder = Path(tempfile.mkdtemp())
        root = folder / "workshop-tests-old"
        root.mkdir()
        chain, path = [], root
        for _ in range(600):
            path = path / "d"
            path.mkdir()
            chain.append(path)

        def unseal():
            for sealed in chain:
                if not os.path.lexists(sealed):
                    return
                os.chmod(sealed, 0o700)

        self.addCleanup(unseal)
        for sealed in reversed(chain):
            os.chmod(sealed, 0)
        os.utime(root, (time.time() - DAY - 60,) * 2)
        err = io.StringIO()
        raised = None
        with contextlib.redirect_stderr(err):
            try:
                sweep(folder)
            except Exception as exc:
                raised = type(exc).__name__
        self.assertIsNone(raised)
        self.assertTrue(not root.exists() or str(root) in err.getvalue())


if __name__ == "__main__":
    unittest.main()
