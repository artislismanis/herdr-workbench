import isolation  # noqa: F401
import unittest

import test_scratchpads


class Held(unittest.TestCase):
    """A running session keeps its scratchpad however a stray transcript spells a path to it."""

    def test_a_folder_above_or_inside_a_live_sessions_scratchpad_stays_too(self):
        for spell in (lambda pad: pad.parent, lambda pad: pad / "node_modules"):
            case = test_scratchpads.Scratchpads()
            case.setUp()
            self.addCleanup(case.doCleanups)
            case.setUp_config()
            theirs = case.session("theirs")  # running now, and its own transcript doesn't list this run's folder
            named = spell(theirs)
            with self.subTest(named=named.relative_to(case.sessions)):
                case.session("stray", [case.files()], later=lambda pad: {"additionalWorkingDirectories": [], "scratchpadDirectory": str(named)})
                case.record("1", "theirs")
                case.land()
                self.assertTrue((theirs / "node_modules").exists(), "a running session's scratchpad was removed")


if __name__ == "__main__":
    unittest.main()
