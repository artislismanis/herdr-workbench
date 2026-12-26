"""The names in the saved files, where the code has another: docs/reference/run-files.md, The names in the saved files. It imports nothing from workshop, so a script can read it."""

from collections.abc import Callable
from fnmatch import fnmatchcase
from functools import lru_cache
from typing import Any, NamedTuple

RUNS, EVENTS, OLD_FAULTS = "runs/*.json", "events.jsonl", "runs/*/old-faults.json"
RECORD = "workstreams/*/record.json"


class Row(NamedTuple):
    """One name. `saved` is a path of saved keys, as `tickets.*.ticket`, and with `=` a value of that key, as `type=landed`.

    `*` is each item of a list, or each key that no other row names.
    """

    file: str  # RUNS, EVENTS, OLD_FAULTS, RECORD or a pattern for a path in the state folder. The decision log goes by EVENTS
    saved: str
    code: str  # the key or value in the code, never a path
    read_only: bool = False  # an old name that is never written, so another row has the same `code` and is written


ROWS: tuple[Row, ...] = (
    Row(RUNS, "plan_clash.open.*.ticket", "work_item"),
    Row("follow-ups.json", "drafts.*.ticket", "work_item"),
    Row(OLD_FAULTS, "*.ticket", "work_item"),
    Row(RECORD, "tickets", "work_items"),
    Row(RECORD, "tickets.*.ticket", "work_item"),
    Row(RECORD, "log.*.ticket", "work_item"),
    Row(RUNS, "self_reviewed", "your_reviewed"),
)


class _Node:
    """What the rows say of one place in a file, by its saved path."""

    def __init__(self) -> None:
        self.keys: tuple[dict[Any, str], dict[Any, str]] = {}, {}  # to the code, and back
        self.values: tuple[dict[str, str], dict[str, str]] = {}, {}
        self.below: dict[Any, _Node] = {}


@lru_cache
def _tree(rows: tuple[Row, ...], file: str) -> _Node | None:
    top = _Node()
    for row in (mine := [row for row in rows if fnmatchcase(file, row.file)]):
        path, is_value, value = row.saved.partition("=")
        *above, last = path.split(".")
        node = top
        for part in above + [last] * bool(is_value):
            node = node.below.setdefault(part, _Node())
        names, old = (node.values, value) if is_value else (node.keys, last)
        names[0][old] = row.code
        if not row.read_only:
            names[1][row.code] = old
    return top if mine else None


def _mapped(node: _Node | None, back: bool, found: Any) -> Any:
    if node is None:
        return found
    if isinstance(found, dict):
        names, written = node.keys[back], node.keys[1]
        # Two keys can end as one. The last here wins: a name that is written, then an old one, then one with no row.
        kept = {names.get(key, key): key for key in sorted(found, key=lambda key: (key in names, written.get(names.get(key)) == key))}
        return {name: _mapped(node.below.get(name if back else key, node.below.get("*")), back, value) for key, value in found.items() if kept[name := names.get(key, key)] == key}
    if isinstance(found, (list, tuple)):
        return [_mapped(node.below.get("*"), back, value) for value in found]
    return node.values[back].get(found, found) if isinstance(found, str) else found


def _turn(file: str, back: bool) -> Callable[[Any], Any]:
    node, shape = _tree(ROWS, file), list if fnmatchcase(file, OLD_FAULTS) else dict
    return lambda found: _mapped(node, back, found) if isinstance(found, shape) else found


def reader(file: str) -> Callable[[Any], Any]:
    """Turns what a file holds into the names in the code. Get it once for a log, and call it on each line."""
    return _turn(file, False)


def writer(file: str) -> Callable[[Any], Any]:
    """Turns what the code holds into the names for the file."""
    return _turn(file, True)
