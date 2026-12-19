import isolation  # noqa: F401
import json
import unittest

import test_scratchpads


class RecordEmpty(unittest.TestCase):
    """What a session record must prove before its scratchpad, or every scratchpad, is left or taken."""

    def landed(self, **changes):
        """A run landed beside a running session's record with these changes: whether that session's scratchpad is there, whether the run's own is, and what was logged."""
        case = test_scratchpads.Scratchpads()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.setUp_config()
        theirs, own = case.session("theirs"), case.session("own", [case.files()])
        case.session("stray", [case.files()], later=lambda pad: {"additionalWorkingDirectories": [], "scratchpadDirectory": str(theirs)})
        case.record("1", "theirs")
        path = case.root / "claude-config" / "sessions" / "1.json"
        record = json.loads(path.read_text(encoding="utf-8")) | changes
        path.write_text(json.dumps({k: v for k, v in record.items() if v is not None}), encoding="utf-8")
        self.assertEqual(case.land().landed, "merged")
        return theirs.exists(), own.exists(), bool(case.reasons())

    def test_a_running_sessions_scratchpad_stays_when_a_field_of_its_record_is_empty(self):
        for field in ("procStart", "sessionId", "cwd"):
            with self.subTest(field=field):
                theirs, _, logged = self.landed(**{field: ""})
                self.assertEqual((theirs, logged), (True, True))

    def test_a_record_whose_pid_was_reused_stops_no_cleanup_when_it_lacks_a_field(self):
        _, own, logged = self.landed(procStart="1", cwd=None)  # a live pid, started at another time, so its session has ended
        self.assertEqual((own, logged), (False, False))


if __name__ == "__main__":
    unittest.main()
