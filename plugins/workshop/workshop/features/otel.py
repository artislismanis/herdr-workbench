"""Sends the events in events.jsonl as OTel log records to where Claude Code's telemetry goes: otel.md."""

import contextlib
import fcntl
import json
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from .. import events
from ..doctor import Result
from ..engine import Engine
from ..pipeline import state_root
from ..shell import ToolError
from ..tools import OTEL_TAGS, claude_settings
from . import Command

STATE = "otel.json"  # how far each send has got, as byte offsets in events.jsonl, and the last failure said
LIMIT = 5  # seconds a tick gives the whole send
PAST_LIMIT = 30  # seconds the command gives each request
BATCH = 500
REFUSED = (400, 413, 422)  # the records themselves are at fault, so sending them again can't help. A bad token or path is not.
GRPC = "Claude Code's telemetry is set to gRPC, which workshop can't send, so no event goes out. Set the protocol to `http/protobuf`."
OFF = "Telemetry isn't set up in the `env` block of your Claude settings, so there's nowhere to send to."


@dataclass(frozen=True)
class Target:
    url: str
    headers: dict[str, str]
    ca: str
    host: str
    grpc: bool


class Failed(Exception):
    """Why a send didn't land, in words that hold no header value and nothing the store said."""


def _pairs(text: str) -> dict[str, str]:
    return {key.strip(): unquote(value.strip()) for key, found, value in (pair.partition("=") for pair in text.split(",")) if found}


def target() -> Target | None:
    """From your Claude settings alone: the tick has none of the variables, and an agent's environment holds its own tags."""
    env = {name: str(value) for name, value in claude_settings().get("env", {}).items()}
    logs = env.get("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT", "")
    base = env.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
    enabled = env.get("CLAUDE_CODE_ENABLE_TELEMETRY", "").lower() in ("1", "true", "yes", "on")
    if not (enabled and "otlp" in env.get("OTEL_LOGS_EXPORTER", "").split(",") and (logs or base)):
        return None
    return Target(
        url=logs or f"{base.rstrip('/')}/v1/logs",
        headers=_pairs(env.get("OTEL_EXPORTER_OTLP_HEADERS", "")) | _pairs(env.get("OTEL_EXPORTER_OTLP_LOGS_HEADERS", "")),
        ca=env.get("NODE_EXTRA_CA_CERTS", ""),
        host=_pairs(env.get(OTEL_TAGS, "")).get("host", ""),
        grpc=env.get("OTEL_EXPORTER_OTLP_LOGS_PROTOCOL", env.get("OTEL_EXPORTER_OTLP_PROTOCOL", "")) == "grpc",
    )


def _value(found: Any) -> dict[str, Any]:
    if isinstance(found, bool):  # before int, which it also is
        return {"boolValue": found}
    if isinstance(found, int):
        return {"intValue": str(found)}
    if isinstance(found, float):
        return {"doubleValue": found}
    if isinstance(found, list):
        return {"arrayValue": {"values": [_value(one) for one in found]}}
    if isinstance(found, dict):
        return {"kvlistValue": {"values": _attributes(found)}}
    return {"stringValue": str(found)}


def _attributes(found: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"key": key, "value": _value(value)} for key, value in found.items() if value is not None]


def record(line: dict[str, Any], table: dict[str, events.Event]) -> dict[str, Any]:
    """Only the fields the table marks, so one with no mark, or not in the table, stays here."""
    event = table.get(line["type"])
    known = events.COMMON | (event.required | event.optional | event.retired if event else {})
    sent = {known[name].sent_as or name: value for name, value in line.items() if name in known and known[name].mark}
    at = int(datetime.fromisoformat(line["at"]).timestamp())
    return {"timeUnixNano": str(at * 1_000_000_000), "body": {"stringValue": line["type"]}, "attributes": _attributes(sent)}


def _why(bad: Exception) -> str:
    """Never the text of a ValueError, as http.client quotes a header it won't send, token and all."""
    if isinstance(bad, ssl.SSLCertVerificationError):
        return f"its certificate didn't verify: {bad.verify_message}"
    if isinstance(bad, ValueError):
        return "the endpoint or a header isn't valid"
    if isinstance(bad, TimeoutError):
        return "it took too long to answer"
    return (bad.strerror if isinstance(bad, OSError) else "") or type(bad).__name__


def post(to: Target, body: bytes, wait: float) -> tuple[int, bytes]:
    """In a thread, as a socket's timeout starts again with each byte and a name lookup has none."""
    try:
        url = urlsplit(to.url)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError
        if url.scheme == "https":
            context = ssl.create_default_context()
            context.verify_flags &= ~ssl.VERIFY_X509_STRICT  # Claude Code accepts a private CA that this refuses
            if to.ca:
                context.load_verify_locations(to.ca)
            connection: HTTPConnection = HTTPSConnection(url.hostname, url.port, timeout=wait, context=context)
        else:
            connection = HTTPConnection(url.hostname, url.port, timeout=wait)
    except (OSError, HTTPException, ValueError) as bad:
        raise Failed(_why(bad)) from None
    answer: list[tuple[int, bytes] | Exception] = []
    late = threading.Event()

    def send() -> None:
        try:
            connection.connect()
            if late.is_set():  # it would land after being counted as failed, and then be sent again
                return
            connection.request("POST", url.path or "/", body, {**to.headers, "Content-Type": "application/json"})
            response = connection.getresponse()
            answer.append((response.status, response.read(65536)))
        except (OSError, HTTPException, ValueError) as bad:
            answer.append(bad)

    thread = threading.Thread(target=send, daemon=True)
    thread.start()
    thread.join(wait)
    if thread.is_alive() or not answer:
        late.set()
        if sock := connection.sock:
            with contextlib.suppress(OSError):  # already closed
                sock.shutdown(socket.SHUT_RDWR)
        raise Failed("it took too long to answer")
    connection.close()
    if isinstance(answer[0], Exception):
        raise Failed(_why(answer[0])) from None
    return answer[0]


def _lines(log: Path, start: int, end: int) -> Iterator[tuple[int, dict[str, Any] | None]]:
    """Each whole line between two offsets, with the offset after it. None for one that isn't an event."""
    if not log.exists():
        return
    with log.open("rb") as found:
        found.seek(start)
        while start < end and (raw := found.readline()).endswith(b"\n"):
            start += len(raw)
            try:
                line = json.loads(raw)
                datetime.fromisoformat(line["at"]), line["type"]
                yield start, line
            except (ValueError, KeyError, TypeError):
                yield start, None


def _end(log: Path) -> int:
    """The offset after the last whole line, as one still being written waits for its end."""
    data = log.read_bytes() if log.exists() else b""
    return data.rfind(b"\n") + 1


def _refused(status: int, answer: bytes, count: int) -> int:
    if status in REFUSED:
        return count
    if not 200 <= status < 300:
        raise Failed(f"it answered {status}")
    try:
        return int(json.loads(answer or b"{}").get("partialSuccess", {}).get("rejectedLogRecords", 0))
    except (ValueError, AttributeError, TypeError):
        return 0  # it took them, whatever it wrote back


def deliver(to: Target, log: Path, start: int, end: int, stream: str, left: Callable[[], float], save: Callable[[int, int], None], answered: set[str]) -> None:
    """Sends oldest first, saving how far it got and how many were refused after each request. A backlog's requests each get a `service.namespace` of their own: the collector sends them on in any order, and Loki drops what comes late to a stream."""
    size = BATCH
    while (wait := left()) > 0:
        lines = _lines(log, start, end)
        batch = [one for _, one in zip(range(size), lines)]
        lines.close()
        if not batch:
            return
        table, refused = events.table(), 0
        apart = stream if stream == "live" and batch[-1][0] >= end else f"{stream}-{start}"
        resource = {"service.name": "workshop", "service.namespace": apart, **({"host": to.host} if to.host else {})}
        records = [record(line, table) for _, line in batch if line]
        if records:
            body = {"resourceLogs": [{"resource": {"attributes": _attributes(resource)}, "scopeLogs": [{"scope": {"name": "workshop"}, "logRecords": records}]}]}
            status, answer = post(to, json.dumps(body).encode(), wait)
            if status in REFUSED and len(records) > 1:
                size = len(batch) // 2  # down to the one it won't take
                continue
            if refused := _refused(status, answer, len(records)):
                answered.add(f"it answered {status}" if status in REFUSED else "its answer counted them as refused")
        start, size = batch[-1][0], BATCH
        save(start, refused)


@contextlib.contextmanager
def _alone(root: Path) -> Iterator[bool]:
    """A lock of its own, as a send must not hold workshop's. False where another send has it."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / "otel.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def _started(engine: Engine, log: Path) -> dict[str, Any]:
    """The state, with where live events start set the first time: what was logged before is the past."""
    state = engine.store.read(STATE)
    if "start" not in state:
        state |= {"start": (end := _end(log)), "live": end, "past": 0}
        engine.store.write(STATE, state)
    return state


def _send(engine: Engine, to: Target, state: dict[str, Any], cursor: str, end: int, left: Callable[[], float]) -> str:
    """From the offset under `cursor` to `end`. What the store refused is said once, whether or not the rest landed, and returned."""
    before, answered = state.get("refused", 0), set[str]()

    def save(at: int, refused: int) -> None:
        state[cursor], state["refused"] = at, state.get("refused", 0) + refused
        engine.store.write(STATE, state)

    try:
        deliver(to, engine.store.root / "events.jsonl", state[cursor], end, cursor, left, save, answered)
    finally:
        lost = state.get("refused", 0) - before
        said = f"the store refused {lost} of the events, as {' and '.join(sorted(answered))}, so they're skipped" if lost else ""
        if said:
            print(f"Telemetry: {said}")
    return said


def consult(engine: Engine, cfg: dict[str, Any]) -> None:
    """The tick's send of what was logged since the last one. It finds nothing for `settle`, and runs here as this is outside the lock."""
    if (to := target()) is None or to.grpc:
        return
    log = engine.store.root / "events.jsonl"
    with _alone(engine.store.root) as alone:
        if not alone:
            return
        first = "start" not in engine.store.read(STATE)
        state = _started(engine, log)
        if first:
            return
        deadline, said = time.monotonic() + LIMIT, ""
        try:
            _send(engine, to, state, "live", _end(log), lambda: deadline - time.monotonic())
        except Failed as bad:
            said = str(bad)
        if said != state.get("said", ""):
            state["said"] = said
            engine.store.write(STATE, state)
            print(f"Telemetry: events aren't going out, as {said}" if said else "Telemetry: events are going out again")


def send_past(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    if (to := target()) is None or to.grpc:
        raise ToolError(GRPC if to else OFF)
    log = engine.store.root / "events.jsonl"
    with _alone(engine.store.root) as alone:
        if not alone:
            raise ToolError("Another send of events is running, so try again in a moment.")
        state = _started(engine, log)
        try:
            refused = _send(engine, to, state, "past", state["start"], lambda: PAST_LIMIT)
        except Failed as bad:
            raise ToolError(f"The send stopped, as {bad}. Run it again to carry on from where it got to.") from None
    if refused:
        raise ToolError(f"Sent, but {refused}.")
    print("The past events are sent.")


def doctor(cfg: dict[str, Any]) -> list[Result]:
    if (to := target()) is None:
        return []
    path = state_root() / STATE  # not through a Store, which makes its folder
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    said = [f"the last send failed, as {state['said']}"] if state.get("said") else []
    said += [f"the store has refused {state['refused']} events"] if state.get("refused") else []
    note = GRPC if to.grpc else ". ".join(said)
    return [Result("events go to the telemetry store", True, note=note)]  # a store that is down must not fail an update


COMMANDS = {"send-past": Command("send-past", 0, send_past)}
