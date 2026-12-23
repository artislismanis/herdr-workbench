"""ticket.json: the ticket as its run last read it, so a step needn't ask the source. docs/reference/run-files.md says who still reads it live."""

import json
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from .sources import Source, Ticket
from .store import Run, Store, write_json

FILE = "ticket.json"
Read = tuple[Ticket, list[tuple[str, str]]]


def live(source: Source, key: str) -> Read:
    """The ticket from its source, and what the tickets before it agreed."""
    return source.get(key), source.upstream(key) if hasattr(source.__class__, "upstream") else []  # type: ignore[attr-defined]  # only ticket sources have it


def save(store: Store, run: Run, read: Read) -> None:
    write_json(store.files(run) / FILE, {"ticket": asdict(read[0]), "decided": read[1]})


def kept(store: Store, run: Run, source: Callable[[], Source]) -> Read:
    """The copy. With none, or a damaged one, the source is asked and its answer saved."""
    try:
        return _parsed(json.loads((store.files(run) / FILE).read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError):
        read = live(source(), run.key)
        save(store, run, read)
        return read


def _parsed(found: Any) -> Read:
    ticket = Ticket(**found["ticket"])
    if not all(isinstance(text, str) for text in (ticket.key, ticket.title, ticket.body, ticket.url, ticket.context)):
        raise TypeError("a field of the ticket is no text")
    return ticket, [(str(key), str(text)) for key, text in found["decided"]]
