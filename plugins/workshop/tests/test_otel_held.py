"""After a failed send, events go one at a time until none wait. A refused one is named."""

import isolation  # noqa: F401
import json
import time
import unittest
from unittest import mock

from test_otel import Telemetry, records
from workshop.features import otel


class Held(Telemetry):
    def test_only_the_refused_event_and_later_ones_wait_and_doctor_names_it(self):
        self.on()
        for kind in ("resumed", "ready", "approved"):
            self.note(kind)
        self.server.reply = lambda body: (400 if '"ready"' in json.dumps(body) else 200, {})
        for _ in range(3):
            self.tick()
        self.assertEqual(self.types(), ["resumed"])
        self.assertRegex(otel.doctor({})[0].note, r"\bready\b")
        self.server.reply = lambda body: (200, {})
        self.tick()
        self.assertEqual(self.types(), ["resumed", "ready", "approved"])
        self.assertEqual(otel.doctor({})[0].note, "")

    def test_events_go_one_at_a_time_until_none_wait(self):
        self.on()
        for _ in range(5):
            self.note("resumed")
        self.server.reply = lambda body: (503, {})
        self.tick()

        def slow(body):
            time.sleep(0.4)
            return 200, {}

        def sizes():
            return [len(records(body)) for _, _, body, status in self.server.got if status == 200]

        self.server.reply = slow
        with mock.patch.object(otel, "LIMIT", 1):
            for _ in range(6):
                self.assertNotIn("aren't going out", self.tick())
        self.assertEqual(sizes(), [1] * 5)
        self.server.reply = lambda body: (200, {})
        for _ in range(3):
            self.note("resumed")
        self.tick()
        self.assertEqual(sizes()[5:], [3])


if __name__ == "__main__":
    unittest.main()
