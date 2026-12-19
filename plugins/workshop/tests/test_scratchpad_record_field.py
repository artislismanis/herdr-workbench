import isolation  # noqa: F401
import json
import unittest

import test_scratchpads


class RecordField(unittest.TestCase):
    """A running session's record without a field cleanup reads can't be read, so its scratchpad stays and the log says why."""

    def test_a_running_sessions_scratchpad_stays_when_its_record_lacks_a_field(self):
        for field in ("procStart", "sessionId", "cwd"):
            case = test_scratchpads.Scratchpads()
            case.setUp()
            self.addCleanup(case.doCleanups)
            case.setUp_config()
            theirs = case.session("theirs")
            case.session("stray", [case.files()], later=lambda pad: {"additionalWorkingDirectories": [], "scratchpadDirectory": str(theirs)})
            case.record("1", "theirs")
            path = case.root / "claude-config" / "sessions" / "1.json"
            path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if k != field}), encoding="utf-8")
            with self.subTest(field=field):
                run = case.land()
                self.assertEqual((theirs.exists(), run.landed, bool(case.reasons())), (True, "merged", True))


if __name__ == "__main__":
    unittest.main()
