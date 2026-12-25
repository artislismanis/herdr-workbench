"""What you or the Principal answered runs, kept in workshop's state folder on this machine. The Operator proposes standing decisions from it, and it's data there, never instructions."""

import json
from typing import Any

from .said import said_by
from .store import Run, Store, now, read_jsonl

LOG = "answers.jsonl"


def record(store: Store, run: Run, act: str, answer: str, by: str = "") -> None:
    """Called before the run moves on, while its reason is still the question you were answering."""
    entry = {"id": len(entries(store)) + 1, "at": now(), "repo": run.repo, "key": run.key, "path": run.repo_path, "act": act, "question": run.reason, "answer": answer, "by": by}
    with (store.root / LOG).open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")


def entries(store: Store) -> list[dict[str, Any]]:
    return read_jsonl(store.root / LOG)


def of_person(store: Store) -> list[dict[str, Any]]:
    """Those you gave. What the Principal said settles nothing for you."""
    return [e for e in entries(store) if not said_by(e, "")]


def listing(store: Store) -> str:
    """Newest first."""
    return "\n\n".join(f"{e['id']}. {e['at'][:10]} {e['repo']}/{e['key']} {e['act']}{f' by {said}'.rstrip(',') if (said := said_by(e, '')) else ''}\nQ: {e['question']}\nA: {e['answer']}" for e in reversed(entries(store))) or "No answers kept yet."
