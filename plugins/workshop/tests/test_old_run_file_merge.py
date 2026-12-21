import isolation  # noqa: F401
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cli_patch import cli_patch
from workshop import __main__ as cli
from workshop import tools
from workshop.engine_base import DROPPED, MERGING

URL = "https://github.com/o/r/pull/9"


class OldRunFileWritesNothing(unittest.TestCase):
    """A command refused over an old run file leaves your go, the PR and the notices as they were."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = Path(tmp.name) / "config.toml"
        config.write_text(f'[repos.repo]\npath = "{tmp.name}"\nmerge = "admin"\n', encoding="utf-8")
        env = mock.patch.dict(os.environ, {"WORKSHOP_CONFIG": str(config), "XDG_STATE_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.store = cli.Store(cli.state_root())
        self.store.save(cli.Run("repo", "DE-0", tmp.name, "main", {"steps": [{"id": "implement"}]}, state="working"))
        path = self.store.path("repo", "DE-0")
        saved = json.loads(path.read_text(encoding="utf-8"))
        del saved["state"]
        path.write_text(json.dumps(saved | {"status": "parked"}), encoding="utf-8")

    def refused(self, *argv):
        err = io.StringIO()
        with cli_patch("repo_of", return_value=("repo", "9")), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        self.assertEqual(code, 1, err.getvalue())
        self.assertIn("no `state`", err.getvalue())

    def test_a_refused_merge_cancel_keeps_the_go(self):
        go = {URL: {"approved": "a1", "from": "a1", "base": "b1", "branch": "main", "checks": ["ci"], "since": 1000.0, "rounds": 1, "run": "repo/DE-0"}}
        self.store.write(MERGING, go)
        self.refused("merge-cancel", URL)
        self.assertEqual(self.store.read(MERGING), go)

    def test_a_refused_merge_leaves_the_draft_and_the_notice(self):
        notice = {URL: {"why": "DE-0 was retried", "run": "", "told": True}}
        self.store.write(DROPPED, notice)
        checks = ("a1", [{"name": "ci", "state": "SUCCESS", "link": ""}])
        with mock.patch.object(tools.Tools, "checks", return_value=checks), mock.patch.object(tools.Tools, "pr_state", return_value={"isDraft": True, "reviewDecision": "", "state": "OPEN"}), mock.patch.object(tools.Tools, "mark_ready") as ready:
            self.refused("merge", URL, "a1")
        ready.assert_not_called()
        self.assertEqual(self.store.read(DROPPED), notice)


if __name__ == "__main__":
    unittest.main()
