"""Looks once at a merge that waits for the checks leaving draft starts, so the board needn't: merge_wait.md."""

from collections.abc import Callable
from typing import Any

from ..engine import Engine
from ..engine_base import CI_SETTLE
from ..merging import finish_saved
from . import Command

USAGE = "merge-wait <url> <since>"


def merge_wait(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> None:
    engine.person = False  # the go is the saved one, whoever runs this
    engine.wait(CI_SETTLE)
    locked(lambda: finish_saved(engine, cfg, argv[1], argv[2]))


COMMANDS = {"merge-wait": Command(USAGE, 2, merge_wait, names_run=True)}
