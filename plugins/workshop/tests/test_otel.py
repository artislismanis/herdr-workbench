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
MADE_UP = """from ..events import ID, NAME, NUMBER, Event, Field

EVENTS = {"made_up": Event("2026-12-22", "A test logged it.", {"run": Field("an id", mark=ID), "kind": Field("a name", mark=NAME), "count": Field("a number", mark=NUMBER)})}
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
    return [record for stream in body["resourceLogs"] for record in stream["scopeLogs"][0]["logRecords"]]


def attributes(record):
    return {one["key"]: next(iter(one["value"].values())) for one in record["attributes"]}


def placed(body):
    """Each record of a request with the stream it goes in, which with the record is all Loki tells two apart by."""
    return [(attributes(stream["resource"])["service.namespace"], json.dumps(record, sort_keys=True)) for stream in body["resourceLogs"] for record in stream["scopeLogs"][0]["logRecords"]]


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

    def placed(self):
        return [one for _, _, body, _ in self.server.got for one in placed(body)]

    def log(self, *ats):
        with (self.store.root / "events.jsonl").open("a", encoding="utf-8") as log:
            for at in ats:
                log.write(json.dumps({"at": at, "type": "resumed", "repo": "r", "key": "7"}) + "\n")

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

    def test_an_id_a_name_and_a_number_of_a_new_feature_all_go(self):
        with added(made_up_for_this_test=MADE_UP):
            self.on()
            self.note("made_up", run="a1", kind="k", count=3)
            self.tick()
        self.assertEqual(attributes(self.sent()[0]), {"type": "made_up", "repo": "r", "ticket": "7", "run": "a1", "kind": "k", "count": "3"})

    def test_what_goes_out_for_events_that_mix_both(self):
        self.on()
        common = {"type", "repo", "ticket"}
        cases = {
            "spent": ({"step": "qa", "turns": 1, "model": "m", "tokens_in": 1, "tokens_out": 1, "minutes": 1.5, "usd": None, "round": 2, "session_id": "s"}, {"step", "turns", "model", "tokens_in", "tokens_out", "minutes", "round", "session_id"}),
            "finding": ({"step": "ai-review", "id": "F1", "kind": "note", "outcome": "fixed", "round": 1, "model": "m", "reason": "secret"}, {"step", "id", "kind", "outcome", "step_round", "model"}),
            "follow_up_filed": ({"work_item": "8"}, {"other_ticket"}),
            "stop": ({"reason": "secret", "yours": False}, {"held_as", "yours"}),
            "rejected": ({"note": "secret"}, set()),
            "created": ({"work_item": "8", "title": "secret"}, {"other_ticket"}),
            "committed": ({"rules": ["secret"], "held": ["secret"], "secrets": ["secret"], "checks": ["secret"]}, set()),
            "worktree": ({"path": "secret"}, set()),
            "output_unhidden": ({"why": "secret"}, set()),
            "decided": ({"decision": 1, "ask": "secret", "choice": "secret", "via": "chat"}, {"decision", "via"}),
            "denied": ({"step": "qa", "tool": "Bash", "kind": "guard"}, {"step", "tool", "kind"}),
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
        hour = str(int(records(body)[0]["timeUnixNano"]) // 3_600_000_000_000)
        self.assertEqual(resource, {"service.name": "workshop", "service.namespace": hour, "service.instance.id": own, "host": "box"})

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
        reached = []

        def drip(taken):
            reached.append(True)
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
                (self.store.root / otel.STATE).unlink(missing_ok=True)  # or this first tick sends, and takes the one connection
                self.on(url)
                reached.clear()
                self.note("resumed")
                before, started = self.lines(), time.monotonic()
                otel.consult(self.engine, {})
                self.assertLess(time.monotonic() - started, 1)
                self.assertEqual(self.lines(), before)
                self.assertEqual(len(reached), name == "drip")


class Damaged(Telemetry):
    DAMAGE = {
        "bad JSON": b'{"start": 0,',
        "bad bytes": b"\xff\xfe",
        "too deep": b"[" * 100_000,
        "a list": b"[1]",
        "nothing in it": b"{}",
        "no id": b'{"start": 0, "live": 0, "past": 0}',
        "a place that is text": b'{"start": 0, "live": "0", "past": 0, "id": "a"}',
        "a place under zero": b'{"start": 0, "live": -1, "past": 0, "id": "a"}',
        "a count that is text": b'{"start": 0, "live": 0, "past": 0, "id": "a", "too_old": "1"}',
        "behind as a list": b'{"start": 0, "live": 0, "past": 0, "id": "a", "behind": []}',
    }

    def test_a_damaged_file_stops_the_send_alone_and_is_left_as_it_is(self):
        self.on()
        self.note("resumed")
        path = self.store.root / otel.STATE
        for name, damage in self.DAMAGE.items():
            with self.subTest(name):
                path.write_bytes(damage)
                self.assertIn("is damaged", self.tick())
                (found,) = otel.doctor({})
                self.assertTrue(found.ok)
                for part in (str(path), "Delete it", "lose the events not sent yet", "send events twice"):
                    self.assertIn(part, found.note)
                with self.assertRaisesRegex(ToolError, "is damaged.*send events twice"):
                    self.past()
                self.assertEqual((path.read_bytes(), self.server.got), (damage, []))


class ShortLog(Telemetry):
    def test_doctor_says_when_the_log_is_cut_or_gone(self):
        self.log("2026-12-22T10:00:00Z")
        self.on()
        self.log("2026-12-22T10:00:01Z")
        self.tick()
        self.assertEqual(otel.doctor({})[0].note, "")
        log = self.store.root / "events.jsonl"
        for name, change in (("cut", lambda: log.write_text("", encoding="utf-8")), ("gone", log.unlink)):
            with self.subTest(name):
                change()
                (found,) = otel.doctor({})
                self.assertEqual((found.ok, "new events aren't sent" in found.note), (True, True))

    def test_doctor_makes_no_state_folder(self):
        self.set_up()
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.folder / "none")}):
            self.assertEqual(otel.doctor({})[0].note, "")
        self.assertFalse((self.folder / "none").exists())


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


class Streams(Telemetry):
    def test_an_event_goes_the_same_way_in_a_batch_alone_and_again(self):
        self.on()
        self.log("2026-12-22T09:59:59Z", "2026-12-22T10:00:00Z", "2026-12-22T10:59:59Z")
        self.tick()
        together = self.placed()
        self.assertEqual(len(self.server.got), 1)
        self.assertEqual(together[1][0], together[2][0])
        self.assertEqual(int(together[1][0]) - int(together[0][0]), 1)
        self.server.got.clear()
        state = self.store.read(otel.STATE)
        self.store.write(otel.STATE, state | {"live": 0, "behind": {"live": ""}})
        with mock.patch.object(otel, "BATCH", 1):
            self.tick()
        self.assertEqual((len(self.server.got), self.placed()), (3, together))

    def test_a_past_event_goes_the_same_way_as_a_live_one(self):
        self.on()
        self.log("2026-12-22T10:00:00Z")
        self.tick()
        live = self.placed()
        self.server.got.clear()
        state = self.store.read(otel.STATE)
        self.store.write(otel.STATE, state | {"start": state["live"]})
        self.past()
        self.assertEqual(self.placed(), live)

    def test_events_alike_in_the_same_second_stay_apart(self):
        self.on()
        self.log(*["2026-12-22T10:00:00Z"] * 5)
        self.tick()
        self.assertEqual(len(set(self.placed())), 5)
        line = len(self.lines().splitlines(keepends=True)[0])
        self.assertEqual([int(r["timeUnixNano"]) % 10**9 for r in self.sent()], [line * n for n in range(5)])


class TooOld(Telemetry):
    def refuse(self, body):
        if any(int(r["timeUnixNano"]) < 1_700_000_000 * 10**9 for r in records(body)):
            return 400, b"entry has timestamp too old: 2020-01-01T00:00:00Z"
        return 200, {}

    def test_send_past_skips_and_counts_what_is_too_old_and_sends_the_rest(self):
        self.log("2020-01-01T00:00:00Z", "2026-12-22T10:00:00Z", "2020-01-02T00:00:00Z", "2026-12-22T10:00:01Z")
        self.set_up()
        self.server.reply = self.refuse
        with redirect_stdout(io.StringIO()) as out:
            otel.send_past(self.engine, {}, ["send-past"], None)
        self.assertIn("refused 2 events as too old", out.getvalue())
        self.assertEqual([r["timeUnixNano"] for r in self.sent()], [str(at * 10**9 + n * len(self.lines()) // 4) for at, n in ((1_797_933_600, 1), (1_797_933_601, 3))])
        self.assertIn("refused 2 events as too old", otel.doctor({})[0].note)
        self.past()
        self.assertEqual(len(self.sent()), 2)

    def test_a_tick_skips_it_too(self):
        self.on()
        self.log("2020-01-01T00:00:00Z")
        self.server.reply = self.refuse
        self.assertIn("refused 1 events as too old", self.tick())
        self.assertEqual(self.tick(), "")

    def test_another_400_still_holds_the_events(self):
        self.on()
        self.log("2026-12-22T10:00:00Z")
        self.server.reply = lambda body: (400, b"entry too far behind")
        self.assertIn("it answered 400", self.tick())
        self.assertEqual(self.store.read(otel.STATE).get("too_old"), None)


class Unset(Telemetry):
    def test_an_env_of_null_is_not_set_up(self):
        (self.folder / "settings.json").write_text('{"env": null}', encoding="utf-8")
        self.assertEqual((self.tick(), otel.doctor({})), ("", []))
        with self.assertRaisesRegex(ToolError, "isn't set up"):
            self.past()

    def test_an_empty_state_file_is_started_again(self):
        self.on()
        (self.store.root / otel.STATE).write_text("", encoding="utf-8")
        self.assertEqual(otel.doctor({})[0].note, "")
        self.tick()
        self.note("resumed")
        self.tick()
        self.assertEqual(self.types(), ["resumed"])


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


if __name__ == "__main__":
    unittest.main()
