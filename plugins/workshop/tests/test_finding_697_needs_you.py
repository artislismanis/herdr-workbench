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

    def test_a_needs_you_finding_still_reaches_the_person(self):
        run = self.at()
        for _ in range(3):
            if run.current["id"] == "ai-review" and run.status == "running":
                run = self.review(run, base.finding(), base.finding("", "needs you", "F2", summary="A choice"))
        self.assertEqual(run.current["id"], "ai-review")
        self.assertTrue(self.written().endswith("VERDICT: NEEDS_YOU\n"))


if __name__ == "__main__":
    unittest.main()
