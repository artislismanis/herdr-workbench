"""Put a stopped or finished run aside, so the tick leaves it to you: hold.md."""

from collections.abc import Callable
from typing import Any

from ..engine import Engine
from ..reason_codes import ON_HOLD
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
        if run.code_before_hold:
            run.reason_code, run.code_before_hold = run.code_before_hold, ""
        engine.save(run)
        return f"Took {name} off hold."
    reason = " ".join(" ".join(argv[2:]).split())
    if not reason:
        raise ToolError("Say why, as `status` gives the reason.")
    if not engine.holdable(run):
        raise ToolError(f"{name} isn't stopped and has no open PR of its own, so there's nothing to hold.")
    run.hold_reason = reason
    if run.reason_code != ON_HOLD:
        run.reason_code, run.code_before_hold = ON_HOLD, run.reason_code
    engine.save(run)
    return f"{name} is on hold: {reason}"


def hold_command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    locked(lambda: print(hold(engine, argv)))


COMMANDS = {"hold": Command(USAGE, 2, hold_command)}
