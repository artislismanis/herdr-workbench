import isolation  # noqa: F401
import unittest

from test_live_check import Release
from workshop import livecheck


class AgentEndsEarly(Release):
    def test_a_check_that_ends_with_a_run_still_running_drops_that_run(self):
        run = self.land("- Live check: `checks/split.md` on `scratch`, $2.50")
        store = self.inside(run)
        store.save(self.one("3", stands="working"))
        self.engine._live_done(run, run.current)
        self.assertEqual([argv for _, argv in getattr(self.tools, "inner_calls", [])], [("drop", "3")])
        self.assertTrue((self.engine.store.files(run) / "live-check.md").read_text().endswith("VERDICT: FAILED\n"))


if __name__ == "__main__":
    unittest.main()
