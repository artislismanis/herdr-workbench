"""The link to a page that the Principal published, for a run that waits on it: published.md."""

from collections.abc import Callable
from typing import Any

from ..engine import Engine
from ..publishers import ADDRESS, add_link, for_lead, links_of, name_of, unposted
from ..shell import ToolError
from . import Command

USAGE = 'published <[repo/]key> <publisher> "<link>"'


def published(engine: Engine, argv: list[str]) -> str:
    run = engine.store.find(argv[1])
    ref, files = f"{run.repo}/{run.key}", engine.store.files(run)
    name, _, link = " ".join(argv[2:]).strip().partition(" ")  # the board sends both as one word
    link = link.strip()
    if not ADDRESS.fullmatch(link):
        raise ToolError(f"Give the publisher, then one http or https address. {link!r} isn't one. Say `workshop {USAGE}`.")
    waiting = for_lead(unposted(files), engine.publishers) if run.analysing and run.stands == "wait" and run.current is None else []
    if not waiting:
        raise ToolError(f"{ref} isn't waiting for the Principal to publish anything.")
    if not (mine := [place for place in waiting if name_of(place) == name]):
        raise ToolError(f"{ref} has no place waiting for {name}. It waits for: {'; '.join(waiting)}.")
    if used := next((found["place"] for found in links_of(files) if found["link"] == link), ""):
        raise ToolError(f"{ref} already has that link, for {used}. Each place needs a link of its own.")
    add_link(files, mine[0], link)
    engine.store.event(run, "published", place=mine[0], publisher=name, link=link)
    engine._intervened(run, "answer")
    run.stands, run.reason = "working", ""
    engine.save(run)
    return engine.explain(engine.advance(run))


def published_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    locked(lambda: print(published(engine, argv)))


COMMANDS = {"published": Command(USAGE, 2, published_command, names_run=True)}
