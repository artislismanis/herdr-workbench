"""`workshop stats`: stats.md. `workshop/stats.py` works out the figures."""

import json
import sys
import time
from collections.abc import Callable
from typing import Any

from .. import autoapprove
from ..engine import Engine
from ..launch import state_root, work_of
from ..share import parse, write
from ..stats import stats, stats_data
from . import Command, trial, verdict, versions, week_figures


def command(engine: Engine, cfg: dict[str, Any], argv: list[str], locked: Callable) -> int:
    as_json = argv[-1] == "--json"
    words = argv[1:-1] if as_json else argv[1:]
    sharing, since = False, ""
    if any(word == "--share" or word.startswith("--since") for word in words):
        sharing, since, bad = parse(words, as_json)
        if bad:
            print(f"workshop: {bad}", file=sys.stderr)
            return 2
    history = engine.store.history()
    if sharing:
        print(write(state_root(), history, since))
    elif "--by-arm" in words:
        found, judged = trial.rows(history), verdict.trials(history)
        print(json.dumps({"arms": found, "trials": judged}, indent=2) if as_json else trial.render(found) + "\n" * bool(judged) + verdict.render(judged))
        engine.store.note("workshop", "trial", "trial_read")
        for one in judged:
            engine.store.note("workshop", "trial", "trial_verdict", **verdict.logged(one))
    elif "--by-version" in words:
        print(json.dumps({"versions": versions.rows(history), **versions.changes(history)}, indent=2) if as_json else versions.render(versions.changes(history)))
    elif as_json:
        print(json.dumps(stats_data(history, work_of(cfg)) | {"week_figures": week_figures.rows(history, time.time(), work_of(cfg))}, indent=2))
    else:
        print("\n".join([stats(history, work_of(cfg)), *autoapprove.lines(history, cfg, time.time())]))
    return 0


COMMANDS = {"stats": Command("stats [--json | --share [--since <date>]] | stats --by-arm [--json] | stats --by-version [--json]", 0, command, reads=True, json=True)}
