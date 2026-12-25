"""One file here is one feature. Workshop finds each by scanning this folder.

Import no feature file when this module loads. `store.py` imports `events.py`, which imports this.
"""

import importlib
import pkgutil
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from functools import partial
from types import ModuleType
from typing import Any

from ..shell import ToolError


@dataclass(frozen=True)
class Command:
    usage: str
    needs: int
    run: Callable[..., int | None]  # (engine, cfg, argv, locked), where locked(act) takes the lock
    reads: bool = False  # it acts for nobody, so it needs no deny rule
    json: bool = False  # it takes --json, which `run` gets as the last word
    names_run: bool = False  # its first word is a work item or a PR, never text a person wrote


def modules() -> list[ModuleType]:
    found = []
    for name in sorted(info.name for info in pkgutil.iter_modules(__path__)):
        try:
            found.append(importlib.import_module(f"{__name__}.{name}"))
        except BaseException as bad:  # docs/reference/safety.md: anything else would turn the guard off
            raise ToolError(f"features/{name}.py won't import: {type(bad).__name__}: {bad}") from bad
    return found


def having(hook: str) -> dict[str, ModuleType]:
    """Each feature file that has `hook`, by name, in order of name."""
    return {module.__name__.rpartition(".")[2]: module for module in modules() if hasattr(module, hook)}


def checks(cfg: Mapping[str, Any]) -> Iterator[tuple[str, str, bool]]:
    """Each objection of a settings check, as its file's name, what's wrong and whether the check raised."""
    asked = [(name, "check_settings", partial(module.check_settings, cfg[name])) for name, module in having("check_settings").items() if name in cfg]
    asked += [(name, "check_config", partial(module.check_config, cfg)) for name, module in having("check_config").items()]
    for name, hook, check in asked:
        try:
            if bad := check():
                yield name, bad, False
        except Exception as failed:
            yield name, failure(name, hook, failed), True


def bad_settings(cfg: Mapping[str, Any]) -> str:
    """What the first feature file that objects says about its table or the whole config. A check that raises is a ToolError."""
    for _, bad, raised in checks(cfg):
        if raised:
            raise ToolError(bad)
        return bad
    return ""


def doctor_results(cfg: dict[str, Any]) -> list[Any]:
    from ..doctor import Result  # doctor.py imports this file

    found: list[Any] = []
    for name, module in having("doctor").items():
        try:
            found.extend(module.doctor(cfg))
        except Exception as failed:
            found.append(Result(f"feature {name}", False, failure(name, "doctor", failed)))
    found.extend(Result(f"feature {name}", False, bad) for name, bad, _ in checks(cfg))
    return found


def failure(name: str, hook: str, failed: Exception) -> str:
    from .hide_tokens import hide  # here, as this file loads no feature file at import

    return hide(f"features/{name}.py {hook} failed: {type(failed).__name__}: {failed}")


def gather(table: str, old: Mapping[str, Any], old_file: str) -> dict[str, Any]:
    """What the feature files add to `table`. A name two files use is an error that names both."""
    found: dict[str, Any] = {}
    files = dict.fromkeys(old, old_file)
    for module in modules():
        file = f"features/{module.__name__.rpartition('.')[2]}.py"
        added = getattr(module, table, {})
        if not isinstance(added, dict) or not all(isinstance(one, _kind(table)) for one in added.values()):
            raise ToolError(f"{file}: {table} must be a dict of name to {_kind(table).__name__}")
        for name, one in added.items():
            if name in files:
                raise ToolError(f"`{name}` is in both {files[name]} and {file}")
            files[name], found[name] = file, one
    return found


def _kind(table: str) -> type:
    from ..events import Event  # events.py imports this file

    return {"COMMANDS": Command, "EVENTS": Event}[table]
