import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_basewatch  # noqa: E402
from github_fakes import DEPENDABOT, OWN, github, job  # noqa: E402
from workshop.basewatch import look  # noqa: E402
from workshop.engine_base import BASES  # noqa: E402
from workshop.tools import Tools  # noqa: E402


class SameName(test_basewatch.Base):
    def test_a_repo_job_named_dependabot_keeps_its_stop_when_its_rerun_is_cancelled(self):
        self.engine.tools.commit_checks.side_effect = lambda slug, sha: Tools.commit_checks(None, slug, sha)
        self.engine.tools.ignored_checks.side_effect = lambda slug, sha: Tools.ignored_checks(None, slug, sha)
        self.merge(test_basewatch.ONE)
        runs = {1: DEPENDABOT, 2: OWN}
        with github({"merge1": [job(1), job(2)]}, runs):
            look(self.engine)
        with github({"merge1": [job(1), job(2, conclusion="cancelled")]}, runs):
            look(self.engine)
        self.assertEqual(self.engine.store.read(BASES).get(test_basewatch.ONE, {}).get("red"), ["Dependabot"])


if __name__ == "__main__":
    unittest.main()
