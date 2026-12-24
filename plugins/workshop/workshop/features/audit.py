"""A log of each verdict and each yes or no, where every entry holds the hash of the one before. See audit.md."""

import errno
import fcntl
import hashlib
import json
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

from ..shell import ToolError
from ..store import write_json
from . import Command

LOG, RECORD = "audit.jsonl", "audit.json"
TAIL = 65536  # bytes read from the end at first, which holds the last entry
SEALED = re.compile(rb'(\{.*), "hash": "([0-9a-f]{64})"\}', re.DOTALL)
USAGE = "audit verify"


def entry_of(line: dict[str, Any]) -> dict[str, Any] | None:
    """What the log keeps of an event, or nothing. A yes at a gate is an entry of its own, so its `APPROVED` is left out."""
    if line["type"] == "step":
        verdict = line.get("verdict")
        return {name: line.get(name, "") for name in ("at", "type", "repo", "key", "step", "verdict")} if line.get("state") == "done" and verdict != "APPROVED" else None
    if line["type"] == "auto_approved":
        return line | {"by": "workshop"}
    return line if line["type"] in ("independent_verdict", "rule_hit") else None


def _seal(entry: dict[str, Any]) -> tuple[bytes, str]:
    """The line of an entry, and its hash. The hash covers the bytes before it, so no edit reads back the same."""
    body = json.dumps(entry).encode()
    digest = hashlib.sha256(body).hexdigest()
    return body[:-1] + f', "hash": "{digest}"}}\n'.encode(), digest


def _opened(line: bytes) -> dict[str, Any] | None:
    """The entry on a line, or nothing where the line doesn't match its own hash."""
    found = SEALED.fullmatch(line)
    if not found or hashlib.sha256(found[1] + b"}").hexdigest() != found[2].decode():
        return None
    try:
        entry = json.loads(found[1] + b"}")
    except ValueError:
        return None
    return entry | {"hash": found[2].decode()} if type(entry.get("n")) is int and isinstance(entry.get("prev"), str) else None


def _record(root: Path) -> tuple[int, str] | None:
    """The count and the last hash, zero and empty with no record, or None for one that isn't sound."""
    try:
        held = json.loads((root / RECORD).read_bytes())
        return (held["count"], held["hash"]) if type(held["count"]) is int and isinstance(held["hash"], str) else None
    except FileNotFoundError:
        return 0, ""
    except (ValueError, KeyError, TypeError):
        return None


def _follows(entry: dict[str, Any], count: int, digest: str) -> bool:
    return (entry["n"], entry["prev"]) == (count + 1, digest)


def _last_line(log: BinaryIO, size: int) -> bytes:
    """The end of the log from its last line break but one, so a line cut short comes without a break."""
    reach = TAIL
    while True:
        log.seek(max(size - reach, 0))
        data = log.read(reach)
        start = data.rfind(b"\n", 0, -1)
        if start >= 0 or reach >= size:
            return data[start + 1 :]
        reach *= 2


def append(root: Path, entry: dict[str, Any]) -> None:
    """Adds one entry, whole or not at all. The log's own lock orders the writers, as some hold no other."""
    try:
        with (root / LOG).open("a+b", buffering=0) as log:
            fcntl.flock(log, fcntl.LOCK_EX)
            size = log.seek(0, os.SEEK_END)
            # Chained to the record and never to a last line that disagrees with it, or this entry would hide a change: audit.md.
            count, digest = _record(root) or (0, "")
            last = _last_line(log, size)
            ahead = _opened(last.rstrip(b"\n"))
            if ahead and _follows(ahead, count, digest):
                count, digest = ahead["n"], ahead["hash"]
            line, digest = _seal({**entry, "n": count + 1, "prev": digest})
            line = b"\n" * (last != b"" and not last.endswith(b"\n")) + line
            try:
                if log.write(line) != len(line):
                    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
                os.fsync(log.fileno())
                write_json(root / RECORD, {"count": count + 1, "hash": digest})
            except OSError:
                log.truncate(size)
                raise
    except OSError as failed:
        raise ToolError(f"{root / LOG} can't be written, and nothing is decided without it: {failed}") from failed


def check(root: Path) -> tuple[int, list[str]]:
    """How many whole entries the log has, and what is wrong with it. Reads only."""
    try:
        with (root / LOG).open("rb") as log:
            fcntl.flock(log, fcntl.LOCK_SH)
            held, lines = _record(root), log.read().split(b"\n")
    except FileNotFoundError:
        held, lines = _record(root), []
    if lines and not lines[-1]:
        lines.pop()  # what follows the last line break
    wrong: list[str] = []
    entries, last, broken = 0, {"n": 0, "hash": "", "prev": ""}, False
    for number, line in enumerate(lines, 1):
        entry = _opened(line)
        if entry is None:
            wrong.append(f"line {number} was changed, or was never written whole")
            broken = True
            continue
        if not broken and not _follows(entry, last["n"], last["hash"]):
            changed = number > 1 and entry["n"] == last["n"] + 1
            wrong.append(f"line {number - 1} was changed, as line {number} holds another hash for it" if changed else f"line {number} is out of place, as a line was taken out, put in or moved")
        entries, last, broken = entries + 1, entry, False
    if held is None:
        wrong.append(f"{RECORD} can't be read")
    elif not broken and (last["n"], last["hash"]) != held and not _follows(last, *held):
        count, missing = held[0], held[0] - last["n"]
        if missing > 0:
            wrong.append(f"entries are missing after line {len(lines)}, as {RECORD} counts {count} and the last one left is {last['n']}")
        else:
            wrong.append(f"line {len(lines)} was changed, as {RECORD} holds another hash for it" if not missing else f"{RECORD} is gone or behind, as it counts {count} and line {len(lines)} is entry {last['n']}")
    return entries, wrong


def command(engine: Any, cfg: dict[str, Any], argv: list[str], locked: Callable[[Callable[[], Any]], Any]) -> int:
    if argv[1:] != ["verify"]:
        print(f"Usage: workshop {USAGE}", file=sys.stderr)
        return 2
    entries, wrong = check(engine.store.root)
    if wrong:
        print("\n".join([f"The decision log fails its check: {engine.store.root / LOG}", *wrong]))
        return 1
    print(f"The decision log is whole. Entries: {entries}." if entries else "The decision log has no entries.")
    return 0


COMMANDS = {"audit": Command(USAGE, 1, command, reads=True)}
