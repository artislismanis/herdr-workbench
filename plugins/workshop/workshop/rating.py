"""The read that picks a ticket's missing size or risk. An answer in the wrong shape is an error, never a default."""

from collections.abc import Callable
from typing import Any

from . import risk, sizing
from .engine_base import Park
from .shell import ToolError
from .sources import Ticket

READERS = {"size": sizing, "risk": risk}


class Unrated(Park):
    """The ticket has no single size and risk, so it doesn't start."""

    def __init__(self, why: str, retry_at: float = 0.0, failed: str = "", paused_until: float = 0.0, missing: tuple[str, ...] = ()) -> None:
        super().__init__(why)
        self.retry_at, self.failed, self.paused_until, self.missing = retry_at, failed, paused_until, list(missing)
        self.after_read = False  # the lock was let go before this was raised


class ReadsPaused(Unrated):
    """Another ticket's read failed a moment ago, so the tick asks for none. The ticket has not failed, so it gets no Needs you row."""


def ask(engine: Any, name: str, key: str, logged_as: str, kind: str, ticket: Ticket, check: bool = False) -> tuple[str, str]:
    """The `size` or `risk` read and its reason, or neither where the answer is in the wrong shape. Its spend is logged under `logged_as`, and with `check` as no round of a step."""
    reader = READERS[kind]
    answer = engine.tools.claude(reader.prompt(ticket), sizing.MODEL, [], tags={"repo": name, "ticket": key, "step": kind})
    engine.store.note(name, logged_as, "spent", step=kind, **{k: v for k, v in answer.items() if k != "result"}, **({"check": True} if check else {}))
    return reader.parse(answer["result"])


def read(engine: Any, name: str, key: str, logged_as: str, kind: str, ticket: Ticket, check: bool = False) -> str:
    if not (value := ask(engine, name, key, logged_as, kind, ticket, check)[0]):
        raise ToolError("the read gave no answer in the shape asked for")
    return value


def for_filing(engine: Any, name: str, origin: str) -> Callable[[str, Ticket], str]:
    """What a source asks as it files a ticket, with the spend on the run that files it."""
    return lambda kind, ticket: read(engine, name, origin, origin, kind, ticket, check=True)  # filing sends no work back
