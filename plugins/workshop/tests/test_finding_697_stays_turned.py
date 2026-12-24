"""What the check of pre-existing findings turned holds up on a later turn."""

import isolation  # noqa: F401
import os
import unittest
from unittest import mock

import test_pre_existing as base
from fakes import Case
from workshop.review import findings


class Turned(Case):
    writes_notes = True
    at, review, written = base.Runs.at, base.Runs.review, base.Runs.written

    def setUp(self):
        super().setUp()
        none = str(self.root / "none")
        env = mock.patch.dict(os.environ, {"WORKSHOP_PIPELINES": none, "WORKSHOP_REPOS": none, "WORKSHOP_PROMPTS": none})
        env.start()
        self.addCleanup(env.stop)
        self.tools.blames = {"a.py": [3]}

    def test_a_turned_finding_stays_blocking_when_written_again(self):
        run = self.review(self.at(), base.finding())
        run = self.review(run, base.finding("", body="It was there before."))
        self.assertEqual((run.current["id"], findings(self.written())[0]["kind"]), ("implement", "blocking"))


if __name__ == "__main__":
    unittest.main()
