"""One file here is one feature. Workshop finds each by scanning this folder.

Nothing is imported until asked for, as `events.py` asks and `store.py` imports it.
"""

import importlib
import pkgutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from ..shell import ToolError


@dataclass(frozen=True)
class Command:
    usage: str
    needs: int  # the arguments it needs
    run: Callable[..., int | None]  # (engine, cfg, argv, locked), where locked(act) takes the lock
    reads: bool = False  # it only reads, so it needs no deny rule


def modules() -> list[ModuleType]:
    found = []
    for name in sorted(info.name for info in pkgutil.iter_modules(__path__)):
        try:
            found.append(importlib.import_module(f"{__name__}.{name}"))
        except Exception as bad:
            raise ToolError(f"features/{name}.py won't import: {type(bad).__name__}: {bad}") from bad
    return found


def gather(table: str, old: Mapping[str, Any], old_file: str) -> dict[str, Any]:
    """What the feature files add to `table`. A name two files use is an error that names both."""
    found: dict[str, Any] = {}
    files = dict.fromkeys(old, old_file)
    for module in modules():
        file = f"features/{module.__name__.rpartition('.')[2]}.py"
        for name, one in getattr(module, table, {}).items():
            if name in files:
                raise ToolError(f"`{name}` is in both {files[name]} and {file}")
            files[name], found[name] = file, one
    return found
