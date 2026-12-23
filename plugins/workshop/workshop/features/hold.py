"""Put a stopped run aside, so the tick leaves the stop to you: hold.md."""

from collections.abc import Callable
from typing import Any

from ..engine import Engine
from ..shell import ToolError
from . import Command

USAGE = "hold <[repo/]key> <reason> | hold off <[repo/]key>"


def hold(engine: Engine, argv: list[str]) -> str:
    off = argv[1] == "off"
    if off and len(argv) != 3:
        raise ToolError(f"Say `workshop {USAGE}`.")
    run = engine.store.find(argv[2] if off else argv[1])
    name = f"{run.repo}/{run.key}"
    if off:
        if not run.hold_reason:
            raise ToolError(f"{name} has no hold.")
        run.hold_reason = ""
        engine.save(run)
        return f"Took {name} off hold."
    reason = " ".join(" ".join(argv[2:]).split())
    if not reason:
        raise ToolError("Say why, as `status` gives the reason.")
    if run.status not in ("parked", "waiting"):
        raise ToolError(f"{name} isn't stopped, so there's nothing to hold.")
    run.hold_reason = reason
    engine.save(run)
    return f"{name} is on hold: {reason}"


def hold_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    locked(lambda: print(hold(engine, argv)))


COMMANDS = {"hold": Command(USAGE, 2, hold_command)}
