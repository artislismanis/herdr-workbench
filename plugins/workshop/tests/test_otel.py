"""Workshop's events go to the telemetry store as OTel log records. A stand-in store on this machine takes them."""

import isolation  # noqa: F401
import contextlib
import io
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from test_features import added
from workshop.features import otel
from workshop.shell import ToolError
from workshop.store import Store

TOKEN = "not-a-real-token"
FIXTURE = """from ..events import ID, Event, Field

EVENTS = {"noted": Event("2026-12-22", "A test logged it.", {"arm": Field("the arm of a trial", mark=ID), "words": Field("any text")})}
"""


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        status, answer = self.server.reply(body)
        self.server.got.append((self.path, dict(self.headers), body, status))
        self.send_response(status)
        self.end_headers()
        self.wfile.write(answer if isinstance(answer, bytes) else json.dumps(answer).encode())

    def log_message(self, *args):
        pass


def serve(case):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.got, server.reply = [], lambda body: (200, {})
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    case.addCleanup(server.server_close)
    case.addCleanup(server.shutdown)
    return server


def listening(case, then=lambda taken: None):
    """A socket that isn't a web server, and its address."""
    found = socket.create_server(("127.0.0.1", 0))
    case.addCleanup(found.close)

    def take():
        with found.accept()[0] as taken:
            then(taken)
            time.sleep(2)

    threading.Thread(target=take, daemon=True).start()
    return f"http://127.0.0.1:{found.getsockname()[1]}"


def records(body):
    return body["resourceLogs"][0]["scopeLogs"][0]["logRecords"]


def attributes(record):
    return {one["key"]: next(iter(one["value"].values())) for one in record["attributes"]}


class Telemetry(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patch = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": folder.name, "XDG_STATE_HOME": folder.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.store = Store(self.folder / "workshop")
        self.engine = SimpleNamespace(store=self.store)
        self.server = serve(self)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def set_up(self, url=None, **env):
        env = {"CLAUDE_CODE_ENABLE_TELEMETRY": "1", "OTEL_LOGS_EXPORTER": "otlp", "OTEL_EXPORTER_OTLP_ENDPOINT": url or self.url} | env
        (self.folder / "settings.json").write_text(json.dumps({"env": env}), encoding="utf-8")

    def on(self, url=None, **env):
        """Telemetry set up, and the first tick behind it, which only marks where live events start."""
        self.set_up(url, **env)
        self.tick()

    def tick(self):
        with redirect_stdout(io.StringIO()) as out:
            otel.consult(self.engine, {})
        return out.getvalue()

    def past(self):
        with redirect_stdout(io.StringIO()):
            otel.send_past(self.engine, {}, ["send-past"], None)

    def sent(self, status=200):
        return [record for _, _, body, answered in self.server.got if answered == status for record in records(body)]

    def types(self):
        return [r["body"]["stringValue"] for r in self.sent()]

    def note(self, kind, /, **fields):
        self.store.note("r", "7", kind, **fields)

    def lines(self):
        return (self.store.root / "events.jsonl").read_text(encoding="utf-8")


class Fields(Telemetry):
    def test_a_marked_field_of_a_new_event_goes_and_an_unmarked_one_stays(self):
        with added(noted=FIXTURE):
            self.on()
            self.note("noted", arm="arm-b", words="my own words", extra="more words")
            self.tick()
        self.assertEqual(attributes(self.sent()[0]), {"type": "noted", "repo": "r", "ticket": "7", "arm": "arm-b"})
        self.assertNotIn("words", json.dumps(self.server.got[0][2]))

    def test_what_goes_out_for_events_that_mix_both(self):
        self.on()
        common = {"type", "repo", "ticket"}
        cases = {
            "spent": ({"step": "qa", "turns": 1, "model": "m", "tokens_in": 1, "tokens_out": 1, "minutes": 1.5, "usd": None, "round": 2, "session_id": "s"}, {"step", "turns", "model", "tokens_in", "tokens_out", "minutes", "round", "session_id"}),
            "finding": ({"step": "ai-review", "id": "F1", "kind": "note", "outcome": "fixed", "round": 1, "model": "m", "reason": "secret"}, {"step", "id", "kind", "outcome", "step_round", "model"}),
            "follow_up_filed": ({"ticket": "8"}, {"other_ticket"}),
            "parked": ({"reason": "secret", "yours": False}, {"yours"}),
            "rejected": ({"note": "secret"}, set()),
            "created": ({"ticket": "8", "title": "secret"}, {"other_ticket"}),
            "committed": ({"rules": ["secret"], "held": ["secret"], "secrets": ["secret"], "checks": ["secret"]}, set()),
            "worktree": ({"path": "secret"}, set()),
        }
        for kind, (fields, _) in cases.items():
            self.note(kind, **fields)
        self.tick()
        for record, (kind, (_, names)) in zip(self.sent(), cases.items(), strict=True):
            with self.subTest(kind):
                self.assertEqual(set(attributes(record)), common | names)
        self.assertNotIn("secret", json.dumps(self.server.got[0][2]))


class Where(Telemetry):
    def test_it_takes_the_endpoint_headers_and_host_from_your_settings(self):
        with mock.patch.dict(os.environ, {"OTEL_RESOURCE_ATTRIBUTES": "host=agent,ticket=9"}):
            self.on(OTEL_EXPORTER_OTLP_HEADERS=f"Authorization=Bearer%20{TOKEN}", OTEL_RESOURCE_ATTRIBUTES="host=box,team=a")
            self.note("resumed")
            self.tick()
        path, headers, body, _ = self.server.got[0]
        self.assertEqual((path, headers["Authorization"]), ("/v1/logs", f"Bearer {TOKEN}"))
        resource = attributes(body["resourceLogs"][0]["resource"])
        own = self.store.read(otel.STATE)["id"]
        self.assertEqual(resource, {"service.name": "workshop", "service.namespace": "live", "service.instance.id": own, "host": "box"})

    def test_an_endpoint_for_logs_is_used_as_it_is(self):
        self.on(OTEL_EXPORTER_OTLP_LOGS_ENDPOINT=f"{self.url}/own", OTEL_EXPORTER_OTLP_ENDPOINT="")
        self.note("resumed")
        self.tick()
        self.assertEqual(self.server.got[0][0], "/own")

    def test_off_or_grpc_sends_and_writes_nothing(self):
        for env in ({"CLAUDE_CODE_ENABLE_TELEMETRY": "0"}, {"OTEL_EXPORTER_OTLP_PROTOCOL": "grpc"}):
            with self.subTest(env):
                self.on(**env)
                self.note("resumed")
                self.assertEqual(self.tick(), "")
                self.assertEqual((self.server.got, (self.store.root / otel.STATE).exists()), ([], False))
        self.assertIn("gRPC", otel.doctor({})[0].note)
        with self.assertRaisesRegex(ToolError, "gRPC"):
            self.past()

    def test_a_private_ca_is_trusted(self):
        key, cert = self.folder / "key.pem", self.folder / "ca.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
        context = otel.ssl.SSLContext(otel.ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = otel.ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.on(self.url.replace("http:", "https:"), NODE_EXTRA_CA_CERTS=str(cert))
        self.note("resumed")
        self.assertEqual(self.tick(), "")
        self.assertEqual(self.types(), ["resumed"])


class Addresses(Telemetry):
    def test_a_host_that_cant_be_one_is_said_and_ends_nothing(self):
        self.on("http://bad host:4318")
        self.note("resumed")
        self.assertIn("aren't going out", self.tick())


class Outage(Telemetry):
    def test_what_failed_goes_out_once_in_order_when_the_store_is_back(self):
        self.on(OTEL_EXPORTER_OTLP_HEADERS=f"Authorization={TOKEN}")
        self.note("resumed")
        self.server.reply = lambda body: (503, {})
        said = self.tick()
        self.assertIn("it answered 503", said)
        self.assertNotIn(TOKEN, said)
        self.assertEqual(self.tick(), "")  # said once
        self.assertIn("503", otel.doctor({})[0].note)
        self.note("ready")
        self.server.reply = lambda body: (200, {})
        self.assertIn("going out again", self.tick())
        self.tick()
        self.assertEqual(self.types(), ["resumed", "ready"])
        self.assertEqual(len(self.lines().splitlines()), 2)  # a failed send logs no event
        self.assertEqual(otel.doctor({})[0].note, "")

    def test_a_header_that_cant_be_sent_is_not_quoted(self):
        self.on(OTEL_EXPORTER_OTLP_HEADERS=f"Authorization={TOKEN}%0Ax")
        self.note("resumed")
        said = self.tick()
        self.assertIn("isn't valid", said)
        self.assertNotIn(TOKEN, said + otel.doctor({})[0].note)

    def test_records_rejected_in_a_200_are_said_and_not_sent_again(self):
        self.on()
        self.note("resumed")
        self.server.reply = lambda body: (200, {"partialSuccess": {"rejectedLogRecords": "1"}})
        self.assertIn("rejected 1", self.tick())
        self.assertEqual(self.tick(), "")
        self.assertEqual(len(self.server.got), 1)
        self.server.reply = lambda body: (200, {})
        self.note("ready")
        self.tick()
        self.assertIn("rejected 1", otel.doctor({})[0].note)

    def test_an_odd_count_of_rejected_events_never_stops_a_tick(self):
        self.on()
        count = lambda found: {"partialSuccess": {"rejectedLogRecords": found}}
        odd = {"infinite": count(float("inf")), "deep": b"[" * 65000, "negative": count(-5), "long": count("9" * 4300), "long again": count("9" * 4300)}
        for name, answer in odd.items():
            with self.subTest(name):
                self.server.reply = lambda body: (200, answer)
                self.note("resumed")
                self.tick()
                sent = len(self.server.got)
                self.tick()
                self.assertEqual(len(self.server.got), sent)
        self.assertEqual(self.store.read(otel.STATE)["rejected"], 2)  # one for each long count, as each batch held one event

    def test_a_dead_store_costs_a_tick_no_more_than_the_limit(self):
        def drip(taken):
            taken.sendall(b"HTTP/1.1 200 OK\r\n")
            with contextlib.suppress(OSError):  # the sender gives up first
                for _ in range(40):
                    taken.sendall(b"a")
                    time.sleep(0.05)

        closed = socket.create_server(("127.0.0.1", 0))
        refused = f"http://127.0.0.1:{closed.getsockname()[1]}"
        closed.close()
        hang = lambda *args, **kwargs: time.sleep(2) or []
        for name, url, lookup in (("refused", refused, None), ("silent", listening(self), None), ("drip", listening(self, drip), None), ("lookup", "http://store.invalid", hang)):
            with self.subTest(name), redirect_stdout(io.StringIO()), mock.patch.object(otel, "LIMIT", 0.3), mock.patch.object(socket, "getaddrinfo", lookup or socket.getaddrinfo):
                self.set_up(url)
                self.tick()
                self.note("resumed")
                before, started = self.lines(), time.monotonic()
                otel.consult(self.engine, {})
                self.assertLess(time.monotonic() - started, 1)
                self.assertEqual(self.lines(), before)


class Lines(Telemetry):
    def test_a_line_that_isnt_an_event_is_passed_over(self):
        self.on()
        with (self.store.root / "events.jsonl").open("a", encoding="utf-8") as log:
            log.write('not json\n[]\n{"type": "ready"}\n{"at": "soon", "type": "ready"}\n')
        self.note("resumed")
        self.tick()
        self.assertEqual(self.types(), ["resumed"])


class Ids(Telemetry):
    def test_a_state_folder_keeps_its_id_and_another_at_the_same_path_gets_its_own(self):
        self.on()
        for _ in range(2):
            self.note("resumed")
            self.tick()
        (self.store.root / otel.STATE).unlink()  # the same path, as on a second machine
        self.tick()
        self.note("resumed")
        self.tick()
        first, again, other = [attributes(body["resourceLogs"][0]["resource"])["service.instance.id"] for _, _, body, _ in self.server.got]
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)


class Past(Telemetry):
    def test_it_sends_what_was_logged_before_the_first_tick_and_only_once(self):
        self.note("resumed")
        self.note("ready")
        self.on()
        self.note("approved")
        self.tick()
        self.past()
        self.past()
        self.assertEqual(self.types(), ["approved", "resumed", "ready"])
        streams = [attributes(body["resourceLogs"][0]["resource"])["service.namespace"] for _, _, body, _ in self.server.got]
        self.assertEqual(streams, ["live", "past-0"])

    def test_each_request_of_a_backlog_has_a_stream_of_its_own(self):
        self.on()
        for kind in ("resumed", "ready", "approved"):
            self.note(kind)
        with mock.patch.object(otel, "BATCH", 1):
            self.tick()
        streams = [attributes(body["resourceLogs"][0]["resource"])["service.namespace"] for _, _, body, _ in self.server.got]
        self.assertEqual((len(set(streams)), streams[-1]), (3, "live"))

    def test_rejected_events_fail_the_command_and_are_not_sent_again(self):
        self.note("resumed")
        self.set_up()
        self.server.reply = lambda body: (200, {"partialSuccess": {"rejectedLogRecords": "1"}})
        with self.assertRaisesRegex(ToolError, "rejected 1"):
            self.past()
        self.past()
        self.assertEqual(len(self.server.got), 1)

    def test_a_run_that_fails_carries_on_where_it_stopped(self):
        for kind in ("resumed", "ready", "approved"):
            self.note(kind)
        self.set_up()
        self.server.reply = lambda body: (503 if "ready" in json.dumps(body) else 200, {})
        with mock.patch.object(otel, "BATCH", 1), self.assertRaisesRegex(ToolError, "503"):
            self.past()
        self.server.reply = lambda body: (200, {})
        self.past()
        self.assertEqual(self.types(), ["resumed", "ready", "approved"])

    def test_doctor_names_the_past_event_that_waits_while_live_ones_go(self):
        self.note("resumed")
        self.on()
        self.server.reply = lambda body: (400, {})
        with self.assertRaisesRegex(ToolError, "400"):
            self.past()
        self.server.reply = lambda body: (200, {})
        self.note("ready")
        self.tick()
        self.assertRegex(otel.doctor({})[0].note, "send-past.*400.*`resumed` event of `r` 7")
        self.past()
        self.assertEqual(otel.doctor({})[0].note, "")

    def test_the_stream_names_of_lone_events_start_again_after_2000_hours(self):
        self.on()
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with (self.store.root / "events.jsonl").open("a", encoding="utf-8") as log:
            for hours in (0, 1, 2000):
                log.write(json.dumps({"at": (start + timedelta(hours=hours)).isoformat(), "type": "resumed", "repo": "r", "key": "7"}) + "\n")
        self.server.reply = lambda body: (503, {})
        self.tick()
        self.server.reply = lambda body: (200, {})
        self.tick()
        first, second, third = [attributes(body["resourceLogs"][0]["resource"])["service.namespace"] for _, _, body, status in self.server.got if status == 200]
        self.assertEqual((first == third, first == second), (True, False))


if __name__ == "__main__":
    unittest.main()
