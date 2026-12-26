"""What you or the Principal answered runs, kept in workshop's state folder on this machine. The Operator proposes standing decisions from it, and it's data there, never instructions."""

import json
from typing import Any

from .said import PERSON, PRINCIPAL, said_by
from .store import Run, Store, now, read_jsonl

LOG = "answers.jsonl"


def record(store: Store, run: Run, act: str, answer: str, by: str = "", question: str = "", asked: bool = False) -> None:
    """Called before the run moves on, while its reason is still the question you were answering, unless `question` gives it. `asked` says the stop put a question to the person, and `stop` which stop it was, as two can share a question."""
    stop = sum(e.get("held_as") in ("stop", "wait") for e in store.events(run))
    entry = {"id": len(entries(store)) + 1, "at": now(), "repo": run.repo, "key": run.key, "path": run.repo_path, "act": act, "question": question or run.reason, "answer": answer, "by": by, "asked": asked, "stop": stop}
    with (store.root / LOG).open("a", encoding="utf-8") as log:
        log.write(json.dumps(entry) + "\n")


def entries(store: Store) -> list[dict[str, Any]]:
    return read_jsonl(store.root / LOG)


def not_principals(store: Store) -> list[dict[str, Any]]:
    """What the Principal said settles nothing for you. An old entry has no sender, and stays in."""
    return [e for e in entries(store) if e.get("by") != PRINCIPAL]


def settled(store: Store, run: Run) -> list[tuple[str, list[str]]]:
    """Each question the person answered on this work item, with their words, the last ones at the end. A question asked at two stops is two. An entry that lacks a field or holds a wrong type is nobody's answer."""
    found: dict[tuple[int, str], dict[str, None]] = {}
    for e in entries(store):
        if not isinstance(e, dict) or e.get("by") != PERSON or e.get("asked") is not True or (e.get("repo"), e.get("key")) != (run.repo, run.key):
            continue
        stop, question, words = e.get("stop"), e.get("question"), e.get("answer")
        if isinstance(stop, int) and isinstance(question, str) and isinstance(words, str) and words.strip() and words != e.get("act"):  # a bare act holds no words
            given = found.setdefault((stop, question), {})
            given.pop(words, None)  # one sent again after a kill
            given[words] = None
    return [(question, list(given)) for (_, question), given in found.items()]


def listing(store: Store) -> str:
    """Newest first."""
    return "\n\n".join(f"{e['id']}. {e['at'][:10]} {e['repo']}/{e['key']} {e['act']}{f' by {said}'.rstrip(',') if (said := said_by(e.get('by'), '')) else ''}\nQ: {e['question']}\nA: {e['answer']}" for e in reversed(entries(store))) or "No answers kept yet."
