import isolation  # noqa: F401
import importlib
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

HERE = Path(__file__).resolve().parent
KEPT = ("test_lead_act_done", "test_lead_work_item_case", "test_live_check", "test_live_check_acceptance", "test_live_check_agent_ends_early", "test_live_check_comment", "test_live_check_config_toml", "test_live_check_del_char", "test_live_check_fresh_folder", "test_live_check_inner_runs_writable")


class MainKept(unittest.TestCase):
    """The branch keeps what main holds: the live checks after a merge and the lead that resumes a stopped step."""

    def test_the_live_checks_and_the_lead_resume_from_main_are_still_there(self):
        livecheck = importlib.import_module("workshop.livecheck")
        self.assertEqual(set(livecheck.env_of(Path("/s/c"))), {"WORKSHOP_CONFIG", "XDG_STATE_HOME", "WORKSHOP_OUTER_CONFIG", "WORKSHOP_OUTER_STATE_ROOT"})
        self.assertTrue(callable(getattr(importlib.import_module("workshop.lead"), "resume_at", None)))
        self.assertTrue((HERE.parent / "workshop" / "prompts" / "live-check.md").is_file())

    def test_the_tests_of_the_live_checks_and_the_lead_are_there_and_pass(self):
        self.assertEqual([name for name in KEPT if not (HERE / f"{name}.py").is_file()], [])
        suite = unittest.defaultTestLoader.loadTestsFromNames(KEPT)
        result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
        self.assertGreater(result.testsRun, 0)
        self.assertEqual([str(test) for test, _ in result.failures + result.errors], [])


if __name__ == "__main__":
    unittest.main()
