import isolation  # noqa: F401
import unittest

import test_engine_keeping as keeping


class ClashStaleFiles(keeping.Case):
    start, agent_says, later = keeping.FixingConflicts.start, keeping.FixingConflicts.agent_says, keeping.FixingConflicts.later
    URL = keeping.FixingConflicts.URL

    def test_a_later_clean_merge_does_not_keep_the_last_clashs_files(self):
        run = self.agent_says(self.start(), "FIXED")
        self.tools.mergeable, self.tools.tips, self.tools.absent = "CONFLICTING", {"main": "one"}, frozenset({"one"})
        run = self.later(run)
        self.tools.absent = frozenset()
        run = self.agent_says(run, "FIXED")
        self.tools.clashes, self.tools.tips, self.tools.absent = (), {"main": "two"}, frozenset({"two"})
        run = self.later(run)
        step = next(s for s in run.pipeline["steps"] if s["id"] == "fix-conflict")
        self.assertNotIn("a.py", step["then"]["NEEDS_YOU"]["park"])


if __name__ == "__main__":
    unittest.main()
