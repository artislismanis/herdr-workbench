"""Writes a walk case's where.md with the code the engine writes it with, for a run in the state the case stops at.
Usage: where.py <after-tasks|failed-qa|changes-needed|held-fix> <run folder>
The state is set by hand, and tests/test_where.py holds it to the one an engine run reaches."""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from workshop import where  # noqa: E402
from workshop.pipeline import load  # noqa: E402
from workshop.store import Run  # noqa: E402

PARKED = "CI needs something only a person can do. See {folder}/fix-ci.md."


def stop(case: str, folder: Path) -> Run:
    with tempfile.TemporaryDirectory() as empty:  # your own pipelines would otherwise be what gets tested
        kept = dict(os.environ)
        os.environ.update({variable: empty for variable in ("WORKSHOP_PIPELINES", "WORKSHOP_PROMPTS", "WORKSHOP_REPOS")})
        try:
            pipeline = load("fix-ci" if case == "held-fix" else "ticket")
        finally:
            os.environ.clear()
            os.environ.update(kept)
    run = Run(repo="", key="", repo_path="", base="main", pipeline=pipeline)
    run.step = {"after-tasks": 1, "failed-qa": 1, "changes-needed": 1, "held-fix": 0}[case]
    run.last = {"after-tasks": ["tasks", "READY"], "failed-qa": ["qa", "FAILED"], "changes-needed": ["ai-review", "CHANGES_NEEDED"], "held-fix": ["fix-ci", "NEEDS_YOU"]}[case]
    run.ran = {"after-tasks": ["tasks"], "failed-qa": ["tasks", "implement", "qa"], "changes-needed": ["tasks", "implement", "qa", "proof", "ai-review"], "held-fix": ["fix-ci"]}[case]
    if case in ("failed-qa", "changes-needed"):
        run.reworking = [run.last[0], "implement"]
        run.loops[run.last[0]] = 1
    if case == "held-fix":
        run.state, run.reason, run.detail = "held", "ci", PARKED.format(folder=folder)
    return run


if __name__ == "__main__":
    folder = Path(sys.argv[2]).resolve()
    where.write(folder, stop(sys.argv[1], folder))
