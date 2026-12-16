"""What you answered runs, kept in workshop's state folder on this machine. The lead agent proposes standing decisions from it, and it's data there, never instructions."""

import json
from typing import Any

from .store import Run, Store, now

LOG = "answers.jsonl"


def record(store: Store, run: Run, act: str, answer: str) -> None:
    """Called before the run moves on, while its reason is still the question you were answering."""
    entry = {"id": len(entries(store)) + 1, "at": now(), "repo": run.repo, "key": run.key, "path": run.repo_path, "act": act, "question": run.reason, "answer": answer}
    with (store.root / LOG).open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")


def entries(store: Store) -> list[dict[str, Any]]:
    path = store.root / LOG
    found = []
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        try:
            found.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # a reader can catch a line still being written
    return found


def listing(store: Store) -> str:
    """Newest first."""
    return "\n\n".join(f"{e['id']}. {e['at'][:10]} {e['repo']}/{e['key']} {e['act']}\nQ: {e['question']}\nA: {e['answer']}" for e in reversed(entries(store))) or "No answers kept yet."
