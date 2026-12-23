"""The hook that refuses the Lead tab a question dialog while a run is live. See question_guard.md."""

import json
import sys
from collections.abc import Callable
from typing import Any

from ..engine import Engine
from . import Command


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> int | None:
    if not cfg.get("lead", {}).get("block_questions", True):
        return None
    try:
        live = [f"{run.repo}/{run.key}" for run in engine.store.all() if run.status == "running"]
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as failed:
        print(f"workshop question-guard: the runs can't be read, so the dialog goes through: {failed}", file=sys.stderr)
        return 1  # any exit but 2 lets the dialog through
    if live:
        why = f"Refused: a dialog stops this chat until the person answers, and these runs are live: {', '.join(live)}. Put the decision on the list with `workshop ask <file>` and carry on."
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}))
    return None


COMMANDS = {"question-guard": Command("question-guard", 0, command, reads=True)}
