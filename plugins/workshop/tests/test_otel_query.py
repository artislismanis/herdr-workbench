"""An endpoint for logs that holds a query."""

import isolation  # noqa: F401
import unittest

from test_otel import Telemetry


class Query(Telemetry):
    def test_the_query_of_the_endpoint_is_sent(self):
        self.on(OTEL_EXPORTER_OTLP_LOGS_ENDPOINT=f"{self.url}/v1/logs?tenant=a")
        self.note("resumed")
        self.tick()
        self.assertEqual(self.server.got[0][0], "/v1/logs?tenant=a")


if __name__ == "__main__":
    unittest.main()
