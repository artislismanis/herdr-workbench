"""Whether the installed workshop is behind its repo's `main`."""

import time
from collections.abc import Callable
from pathlib import Path

from .engine_base import STOPS
from .shell import run
from .store import Store

STATE = "workshop-update.json"
EVERY = 86400
CHECKOUT = Path(__file__).resolve().parents[3]


def missing(checkout: Path) -> list[str]:
    """The title of each commit on `main` that isn't installed, newest first."""
    run("git", "-C", str(checkout), "fetch", "--quiet", "origin", "main", timeout=60)
    return run("git", "-C", str(checkout), "log", "--format=%s", "HEAD..origin/main").splitlines()


def look(store: Store, checkout: Path = CHECKOUT, clock: Callable[[], float] = time.time) -> None:
    """Once a day, and again after an install. A failed look keeps the last answer and waits a day too, as the timer comes every few minutes."""
    last = store.read(STATE)
    try:
        head = run("git", "-C", str(checkout), "rev-parse", "HEAD").strip()
        if head == last.get("head") and clock() - last["looked"] < EVERY:
            return
        found = last.get("missing", []) if head == last.get("head") else []
        try:
            found = missing(checkout)
        finally:
            store.write(STATE, {"looked": clock(), "head": head, "missing": found})
    except STOPS as failed:
        print(f"Couldn't look for a newer workshop: {failed}")


def how(checkout: Path = CHECKOUT) -> str:
    return f"git -C {checkout} fetch && git -C {checkout} checkout --detach origin/main && {checkout}/install.sh"
