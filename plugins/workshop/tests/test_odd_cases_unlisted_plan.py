"""A plan whose prompt held no list of odd cases logs no count of them."""
import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.features import odd_cases  # noqa: E402
from fakes import Case, to_draft  # noqa: E402


class AskedBeforeTheList(Case):
    def test_a_plan_asked_without_the_list_logs_no_count(self):
        with mock.patch.object(odd_cases, "listing", return_value=""):
            run = self.engine.start("repo", "DE-1", self.root, "main", to_draft(), self.source, cell="M-medium")
        self.assertNotIn("Odd cases", (self.kept() / "prompt-tasks-1.md").read_text(encoding="utf-8"))
        self.finish_agent(run, "ws-fd420d-de-1", "tasks", "VERDICT: READY\n")
        self.assertEqual([e for e in self.engine.store.history() if e["type"] == "odd_cases"], [])


if __name__ == "__main__":
    unittest.main()
