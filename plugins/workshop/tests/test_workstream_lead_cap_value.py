import isolation  # noqa: F401
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fakes import Case  # noqa: E402

from workshop import __main__ as command  # noqa: E402
from workshop import workstreams  # noqa: E402

CFG = {"repos": {"repo": {"source": "github", "path": "."}}}


class CapValue(Case):
    def test_a_cap_that_is_no_finite_number_is_refused_with_a_reason(self):
        store = self.engine.store
        workstreams.split(store, "repo", [("DE-1", ""), ("DE-2", "DE-1")], "The design.")
        for cap in ("inf", "1e999", "five", "$5"):
            with self.subTest(cap=cap), mock.patch.object(command, "config", return_value=CFG), mock.patch.object(command, "config_path", return_value=Path(__file__)), mock.patch.object(command, "state_root", return_value=store.root), mock.patch.object(command, "Engine", return_value=self.engine), contextlib.redirect_stderr(io.StringIO()) as said, contextlib.redirect_stdout(io.StringIO()):
                self.assertNotEqual(command.main(["workstream", "on", "repo/DE-1", cap]), 0)
                self.assertTrue(said.getvalue().strip())
            self.assertFalse(store.read("workstreams/repo--DE-1/record.json").get("lead", {}).get("on"))


if __name__ == "__main__":
    unittest.main()
