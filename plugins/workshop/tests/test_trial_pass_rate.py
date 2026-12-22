import isolation  # noqa: F401
import unittest

from workshop.features import trial


def ev(kind, key, **fields):
    return {"at": "2026-12-10T00:00:00Z", "type": kind, "repo": "alpha", "key": key, **fields}


class PassRate(unittest.TestCase):
    def test_a_round_that_did_its_job_does_not_read_as_a_fail(self):
        for name, verdict in (("sweep", "DONE"), ("investigate", "DONE"), ("ai-review", "APPROVE"), ("fix-ci", "FIXED"), ("reply", "REPLIED")):
            with self.subTest(step=name, verdict=verdict):
                drawn = {"step": name, "arm": "trial", "model": "sonnet", "share": 30}
                log = [ev("claimed", "1"), ev("step", "1", state="running", **drawn), ev("step", "1", state="done", verdict=verdict, **drawn)]
                self.assertNotEqual(trial.rows(log)[0]["pass_rate"], 0.0)
