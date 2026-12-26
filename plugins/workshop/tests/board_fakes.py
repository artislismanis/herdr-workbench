"""Shared by the tests split out of test_board.py: fakes and helpers, never tests of their own."""

import curses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop.events import logged_as
from workshop.store import Run  # noqa: E402


PIPELINE = {"name": "x", "steps": [{"id": "plan", "kind": "agent", "prompt": "tasks.md"}, {"id": "verify", "kind": "agent", "prompt": "ai-review.md"}, {"id": "pr", "kind": "draft_pr"}]}

WIDE = 160

def run(key="1", stands="working", **fields):
    return Run(repo="r", key=key, repo_path="/", base="main", pipeline=PIPELINE, stands=stands, **fields)

def as_saved(found):
    """The fields of a run as its file names them. `self_reviewed` is typed here, so a test fails where its row in `saved_names.py` is wrong."""
    return {"self_reviewed" if name == "your_reviewed" else name: value for name, value in found.items()}

def event(kind, key="1", **fields):
    return {"at": "2026-10-31T12:30:00Z", **logged_as(kind), "repo": "r", "key": key, **fields}

class Pasted:
    """Keys waiting to be read, as curses hands them over."""

    def __init__(self, data):
        self.data = list(data)

    def getch(self):
        return self.data.pop(0) if self.data else curses.ERR

    def timeout(self, delay):
        pass

def texts(lines):
    return [line.text for line in lines]

def joined(lines):
    return "\n".join(texts(lines))

def pr(url="u", move="you", mine=False, state="needs review", **fields):
    return {"repo": "r", "number": 7, "title": "A change", "url": url, "head": "abc1234def", "author": "them", "mine": mine, "move": move, "state": state, "checks": "SUCCESS", "threads": 0, "reviews": {}, "waiting_on": [], "beaten": [], "updated": "2026-11-01T10:00:00Z", **fields}
