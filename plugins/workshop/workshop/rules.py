"""Stops that need no judgement, as trying again almost always clears them. The engine asks here before a run parks, so the lead agent and you get only what's left."""

import re
from dataclasses import dataclass

from .reason_codes import RETRIES


@dataclass(frozen=True)
class Rule:
    name: str
    wait: int = 0  # seconds before it tries again
    times: int = 1  # tries for each step of a run, which nothing renews


GONE = Rule("agent gone")
TIME = Rule("time limit")
COPILOT = Rule("Copilot", wait=10 * 60)
CI = Rule("CI pending")
GITHUB = Rule("GitHub", wait=5 * 60)
QUIET = Rule("quiet")  # told to carry on, as a turn frozen by a dropped connection resumes at once
API = Rule("API error", wait=60)
DIED = Rule("process died", wait=10 * 60)  # long enough for whatever killed it to be over
MISSING = Rule("no report")
RULES = (GONE, TIME, COPILOT, CI, GITHUB, QUIET, API, DIED, MISSING)
WATCH_MORE = 30 * 60  # how much longer CI pending watches
FLAKY = "flaky check"  # not in RULES: a red check is no stop, so the ci step asks for it by name
OPTIONAL = "optional check"  # as FLAKY: the rerun of a red check the base doesn't require
BUSY = "pane busy"  # not in RULES: herdr refusing a pane whose shell isn't ready is no stop, so the start tries again itself
BUSY_WAITS = (5, 10)  # seconds before each further try at that start


def match(reason: str, code: str) -> Rule | None:
    """The rule for a stop with this code and these words at its start, as the rest can quote an agent, a screen or a tool."""
    return next((rule for rule in RULES if code == RETRIES[rule.name][0] and re.match(RETRIES[rule.name][1], reason)), None)
