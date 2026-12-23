"""Stops that need no judgement, as trying again almost always clears them. The engine asks here before a run parks, so the lead agent and you get only what's left."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: str  # matched where the stop's words start, as the rest can quote an agent, a screen or a tool
    wait: int = 0  # seconds before it tries again
    times: int = 1  # tries for each step of a run, which nothing renews


GONE = Rule("agent gone", r"Agent \S+ has gone, so ")
TIME = Rule("time limit", r"\S+ ran past its time limit\. ")  # the full stop keeps it off a qa that changed files
COPILOT = Rule("Copilot", r"Copilot hasn't reviewed the draft after ", wait=10 * 60)
CI = Rule("CI pending", r"CI hasn't finished after ")
GITHUB = Rule("GitHub", r"(?si)\S+ failed: gh \S+ failed: .*(HTTP 50[234]\b|connection (timed out|reset)|i/o timeout|TLS handshake timeout)", wait=5 * 60)
QUIET = Rule("quiet", r"Agent \S+ showed nothing new for ")  # told to carry on, as a turn frozen by a dropped connection resumes at once
API = Rule("API error", r"\S+ finished without writing \S+, as its last turn ended on a passing API error: ", wait=60)
RULES = (GONE, TIME, COPILOT, CI, GITHUB, QUIET, API)
WATCH_MORE = 30 * 60  # how much longer CI pending watches
FLAKY = "flaky check"  # not in RULES: a red check is no stop, so the ci step asks for it by name
OPTIONAL = "optional check"  # as FLAKY: the rerun of a red check the base doesn't require
BUSY = "pane busy"  # not in RULES: herdr refusing a pane whose shell isn't ready is no stop, so the start tries again itself
BUSY_WAITS = (5, 10)  # seconds before each further try at that start


def match(reason: str) -> Rule | None:
    return next((rule for rule in RULES if re.match(rule.pattern, reason)), None)
