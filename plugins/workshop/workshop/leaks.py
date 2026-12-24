"""What a secret looks like, for the commits, the standing decisions and the hook that hides tokens. It never hands back the text it matched, so nothing that uses it can print one.

Imports only shell, as learn imports this.
"""

import math
import re
from collections import Counter

from .shell import ToolError

SHAPES = (
    ("a GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}|\bgithub_pat_[A-Za-z0-9_]{60,}")),
    ("an Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("an AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}|\bxapp-\d-[A-Za-z0-9-]{10,}")),
    ("a Jira token", re.compile(r"\bATATT3[A-Za-z0-9_=+/-]{20,}")),
    ("a private key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")),
)
# A name like token, secret or password, an optional type, then the whole of what's assigned to it: a call or an index after it means code, not a value.
# The last group is what makes it code. The match takes it in, as a pattern that refuses it retries from each name in a long line, which takes minutes.
ASSIGNED = re.compile(
    r"(?i)(?:token|secret|passw(?:or)?d|api[_-]?key)[\w-]{0,64}[\"'\]]*\s*(?::\s*\w+\s*)?(?::=|=>|[:=])\s*([\"']?)([\w+/=.!@#%^&*-]{16,}+)([^\s\"',;)}\]]?)"
)
CODE_NAME = re.compile(r"[A-Za-z_]\w{0,15}(?:[._]\w{1,15})+")  # unquoted, such as self.tools.agent_token
HIDE_HOOK = "workshop hide-tokens"  # here, as features/hide_tokens.py must load without tools.py
ENTROPY = 3.0  # bits a character: words and placeholders sit below, generated values above


class SecretRefused(ToolError):
    """Text that looks like it holds a secret was about to be written."""

    reason_code = "rule"


def _random(value: str) -> bool:
    if value.startswith((".", "/")) or not (re.search(r"[A-Za-z]", value) and re.search(r"\d", value)):  # a path, a word or a number
        return False
    return -sum(n / len(value) * math.log2(n / len(value)) for n in Counter(value).values()) >= ENTROPY


def is_value(quote: str, value: str, after: str = "") -> bool:
    """Whether what ASSIGNED found is a secret, and not code or a placeholder."""
    return not after and _random(value) and (bool(quote) or not CODE_NAME.fullmatch(value))


def kind_of(line: str) -> str:
    """The kind of secret a line looks to hold, or nothing."""
    for kind, shape in SHAPES:
        if shape.search(line):
            return kind
    for found in ASSIGNED.findall(line):
        if is_value(*found):
            return "a password or token"
    return ""


def refusal(kind: str) -> str:
    return f"the decision holds what looks like {kind}, so it isn't written"
