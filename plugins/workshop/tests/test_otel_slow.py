"""A store that answers, but slowly."""

import isolation  # noqa: F401
import time
import unittest
from unittest import mock

from test_otel import Telemetry
from workshop.features import otel


class Slow(Telemetry):
    def test_a_tick_that_got_events_out_doesnt_say_none_go(self):
        self.on()
        for _ in range(5):
            self.note("resumed")

        def slow(body):
            time.sleep(0.4)
            return 200, {}

        self.server.reply = slow
        with mock.patch.object(otel, "BATCH", 1), mock.patch.object(otel, "LIMIT", 1):
            said = self.tick()
        self.assertGreater(self.store.read(otel.STATE)["live"], 0)
        self.assertNotIn("aren't going out", said)


if __name__ == "__main__":
    unittest.main()
