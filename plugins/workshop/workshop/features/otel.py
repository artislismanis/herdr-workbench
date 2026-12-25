"""Sends the events in events.jsonl as OTel log records to where Claude Code's telemetry goes: otel.md."""

import contextlib
import fcntl
import json
import math
import secrets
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

from .. import events, saved_names
from ..doctor import Result
from ..engine import Engine
from ..pipeline import state_root
from ..shell import ToolError
from ..tools import OTEL_TAGS, claude_settings
from . import Command

STATE = "otel.json"  # how far the send has got: otel.md
LIMIT = 5  # seconds a tick gives the whole send
WAIT = 30  # seconds the command gives each request
BATCH = 200
TOO_OLD = b"timestamp too old"  # what Loki says in a 400 for an event past `reject_old_samples_max_age`
GRPC = "Claude Code's telemetry is set to gRPC, which workshop can't send, so no event goes out. Set the protocol to `http/protobuf`."
OFF = "Telemetry isn't set up in the `env` block of your Claude settings, so there's nowhere to send to."
DAMAGED = "`{}` is damaged, so no event goes out. Delete it to send again from the end of the log, and lose the events not sent yet. Don't run `workshop send-past` after that or put back an old copy, as both send events twice."
SHORT = "`events.jsonl` is missing or shorter than what was sent, so new events aren't sent. Put its old lines back ahead of the new ones. Or delete `{}` to send again from its end, and lose the events not sent yet. Don't run `workshop send-past` after a delete, as it can send events twice."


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
    env = {name: str(value) for name, value in (claude_settings().get("env") or {}).items()}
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


def record(line: dict[str, Any], table: dict[str, events.Event], offset: int) -> dict[str, Any]:
    """Only the fields the table marks, so one with no mark, or not in the table, stays here.

    The nanoseconds hold the `offset` of its line, as Loki keeps events that are alike once: otel.md.
    """
    event = table.get(line["type"])
    known = events.COMMON | (event.required | event.optional | event.retired if event else {})
    sent = {known[name].sent_as or name: value for name, value in line.items() if name in known and known[name].mark}
    at = int(datetime.fromisoformat(line["at"]).timestamp())
    return {"timeUnixNano": str(at * 1_000_000_000 + offset % 1_000_000_000), "body": {"stringValue": line["type"]}, "attributes": _attributes(sent)}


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
            connection.request("POST", (url.path or "/") + (f"?{url.query}" if url.query else ""), body, {**to.headers, "Content-Type": "application/json"})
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


def _batch(log: Path, start: int, end: int, size: int) -> tuple[int, list[dict[str, Any]], dict[str, Any]]:
    """Reads up to `size` lines from `start`.

    Gives the offset after them, their records and the last event read. A line that isn't an event is passed over.
    """
    table, named, records, last = events.table(), saved_names.reader(log.name), [], {}
    with log.open("rb") as lines:
        lines.seek(start)
        for _ in range(size):
            if start >= end or not (raw := lines.readline()).endswith(b"\n"):
                break
            with contextlib.suppress(ValueError, KeyError, TypeError):
                line = named(json.loads(raw))
                records.append(record(line, table, start))
                last = line
            start += len(raw)
    return start, records, last


def _end(log: Path) -> int:
    """The offset after the last whole line, as one still being written waits for its end."""
    data = log.read_bytes() if log.exists() else b""
    return data.rfind(b"\n") + 1


def _rejected(answer: bytes, sent: int) -> int:
    """The number of events the store says it rejected, at most the number sent."""
    try:
        return max(0, min(int(json.loads(answer or b"{}").get("partialSuccess", {}).get("rejectedLogRecords", 0)), sent))
    except (ValueError, AttributeError, TypeError, OverflowError, RecursionError):
        return 0  # it took them, whatever it wrote back


def _resources(records: list[dict[str, Any]], own: str, host: str) -> list[dict[str, Any]]:
    """One stream for each hour an event happened in, whatever batch it goes in: otel.md."""
    hours: dict[int, list[dict[str, Any]]] = {}
    for one in records:
        hours.setdefault(int(one["timeUnixNano"]) // 3_600_000_000_000, []).append(one)
    shared = {"service.name": "workshop", "service.instance.id": own, **({"host": host} if host else {})}
    return [{"resource": {"attributes": _attributes(shared | {"service.namespace": str(hour)})}, "scopeLogs": [{"scope": {"name": "workshop"}, "logRecords": found}]} for hour, found in hours.items()]


def send(engine: Engine, to: Target, state: dict[str, Any], cursor: str, end: int, deadline: float = math.inf) -> int:
    """Sends oldest first and moves the offset under `cursor` past what the store took. Gives the count it rejected."""
    rejected, old_before = 0, state.get("too_old", 0)
    behind = state.setdefault("behind", {})
    try:
        while state[cursor] < end and (left := deadline - time.monotonic()) >= LIMIT / 2:
            at, records, last = _batch(engine.store.root / "events.jsonl", state[cursor], end, 1 if cursor in behind else BATCH)
            if at == state[cursor]:  # the log is shorter than it was
                break
            if records:
                body = {"resourceLogs": _resources(records, state["id"], to.host)}
                try:
                    status, answer = post(to, json.dumps(body).encode(), min(left, WAIT))
                    old = status == 400 and TOO_OLD in answer
                    if not old and not 200 <= status < 300:
                        raise Failed(f"it answered {status}")
                except Failed as bad:
                    waiting = f", with the `{last['type']}` event of `{last.get('repo')}` {last.get('key')} at {last['at']} waiting" if len(records) == 1 else ""
                    behind[cursor] = f"{bad}{waiting}"
                    engine.store.write(STATE, state)
                    raise
                if old and len(records) > 1:  # one at a time finds which are too old
                    behind[cursor] = ""
                    engine.store.write(STATE, state)
                    continue
                if cursor in behind:
                    behind[cursor] = ""
                if old:
                    state["too_old"] = state.get("too_old", 0) + 1
                elif lost := _rejected(answer, len(records)):  # not sent again, as that would double the ones it took
                    rejected += lost
                    state["rejected"] = state.get("rejected", 0) + lost
                    print(f"Telemetry: the store took a batch but rejected {lost} of its events")
            state[cursor] = at
            if at >= end:
                behind.pop(cursor, None)
            engine.store.write(STATE, state)
    finally:
        if skipped := state.get("too_old", 0) - old_before:
            print(f"Telemetry: the store refused {skipped} events as too old, so they were skipped")
    return rejected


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


def _shaped(state: Any) -> bool:
    if not (isinstance(state, dict) and isinstance(state.get("id"), str) and isinstance(state.get("behind", {}), dict)):
        return False
    numbers = [state.get(name) for name in ("start", "live", "past")] + [state.get(name, 0) for name in ("rejected", "too_old")]
    return all(type(one) is int and one >= 0 for one in numbers)


def _state(root: Path) -> dict[str, Any]:
    """An empty `otel.json` reads as none, and not through a Store, which makes its folder. A damaged one raises."""
    path = root / STATE
    try:
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if not text.strip():
            return {}
        state = json.loads(text)
    except (ValueError, RecursionError) as bad:
        raise ToolError(DAMAGED.format(path)) from bad
    if not _shaped(state):
        raise ToolError(DAMAGED.format(path))
    return state


def _started(engine: Engine, log: Path) -> dict[str, Any]:
    """The state, with where live events start set the first time: what was logged before is the past."""
    state = _state(engine.store.root)
    if "start" not in state:
        state |= {"start": (end := _end(log)), "live": end, "past": 0, "id": secrets.token_hex(4)}
        engine.store.write(STATE, state)
    return state


def consult(engine: Engine, cfg: dict[str, Any]) -> None:
    """The tick's send of what was logged since the last one. It finds nothing for `settle`, and runs here as this is outside the lock."""
    if (to := target()) is None or to.grpc:
        return
    log = engine.store.root / "events.jsonl"
    with _alone(engine.store.root) as alone:
        if not alone:
            return
        try:
            first = "start" not in _state(engine.store.root)
        except ToolError as damaged:  # the send alone stops, not the tick
            print(f"Telemetry: {damaged}")
            return
        state = _started(engine, log)
        if first:
            return
        said = ""
        try:
            send(engine, to, state, "live", _end(log), time.monotonic() + LIMIT)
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
            lost = send(engine, to, state, "past", state["start"])
        except Failed as bad:
            raise ToolError(f"The send stopped, as {bad}. Run it again to carry on from where it got to.") from None
    if lost:
        raise ToolError(f"Sent, but the store rejected {lost} of the events.")
    print("The past events are sent.")


def doctor(cfg: dict[str, Any]) -> list[Result]:
    if (to := target()) is None:
        return []
    root = state_root()
    try:
        state = _state(root)
    except ToolError as damaged:
        return [Result("events go to the telemetry store", True, note=GRPC if to.grpc else str(damaged))]
    log = root / "events.jsonl"
    behind = state.get("behind", {})
    notes = []
    if (log.stat().st_size if log.exists() else 0) < state.get("live", 0):
        notes.append(SHORT.format(root / STATE).rstrip("."))
    if why := behind.get("live"):
        notes.append(f"the last send failed, as {why}")
    if why := behind.get("past"):
        notes.append(f"the last `workshop send-past` failed, as {why}. Run it again")
    if count := state.get("rejected"):
        notes.append(f"the store rejected {count} of the events, which aren't sent again")
    if count := state.get("too_old"):
        notes.append(f"the store refused {count} events as too old, so they were skipped")
    note = GRPC if to.grpc else ". ".join(notes)
    return [Result("events go to the telemetry store", True, note=note)]  # a store that is down must not fail an update


COMMANDS = {"send-past": Command("send-past", 0, send_past)}
