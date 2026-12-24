"""The one word that says why a run is stopped or held, for code to read: docs/reference/run-files.md, The reason code of a stop."""

import re
from typing import Any

UNKNOWN = "unknown"
ON_HOLD = "on-hold"
CODES = {
    "gate": "A planned step waits for your yes, or you said no at one",
    "question": "An agent or workshop asks you something",
    "rule": "A rule or guard on the diff, the files or the commands stopped it",
    "denied": "An agent was refused a command, and asks",
    "failed": "A test, a check or a command failed, or a step had nothing to deliver",
    "rounds": "It was sent back as often as it may be",
    "budget": "It has spent what it may",
    "files": "Another run changes the same files",
    "clash": "Its plan clashes with another plan",
    "conflict": "Its branch clashes with the base, or with the PR below it",
    "usage": "The Claude limit holds it",
    "github": "The hourly limit of GitHub holds it",
    ON_HOLD: "`workshop hold` or a note set it aside",
    "broken": "A tool, an agent or the setup died, hung, ran out of time or can't start",
    "changed": "The branch, the PR or the checkout isn't as workshop left it",
    "report": "What an agent wrote is missing or can't be used",
    UNKNOWN: "Nothing gave a code",
}


def listed(code: object) -> bool:
    """Any value a saved run can hold may be asked about."""
    return isinstance(code, str) and code in CODES


def checked(code: str) -> str:
    if not listed(code):
        raise ValueError(f"{code!r} isn't a reason code: see CODES in workshop/reason_codes.py")
    return code


def code_of(stop: BaseException) -> str:
    """The code of a stop that comes up as an error."""
    return getattr(stop, "reason_code", UNKNOWN)


ASKED = r"[a-z][a-z0-9-]* asks:"  # a waiting run that asked something, not one at a gate
BUDGET = r"It has spent \$"  # a waiting run that stopped for its budget
CARD = "Ask:"  # starts a card workshop writes itself, such as an offer to merge again
CAPPED = re.compile(r"\S+ still says \S+ after \d+ rounds\.")  # how _follow words the stop at a round cap
REFUSED = "The settings refused the agent"
# The group of a stop, read from the words it starts with, as the rest can quote an agent, a person, a screen or a tool.
# The first that matches wins.
KINDS = (
    ("login", r"login:"),
    ("budget", BUDGET),
    ("watch", r"watch:"),
    ("conflict", r"A conflict needs your call|A merge is still in progress|fix-conflict failed:"),
    ("round cap", r"\S+ still says \S+ after \d+ (rounds|tries)|CI still fails|\S+ sent \d+ bad diffs for"),
    ("time limit", r"\S+ ran past its time limit"),
    ("command died", r"\S+ process died"),
    ("agent gone", r"Agent \S+ has gone, so"),
    ("quiet", r"Agent \S+ showed nothing new for"),
    ("deadline", r"\S+ passed its deadline of"),
    ("question", ASKED + r"|Agent \S+ is waiting for an answer in its pane|The ticket needs clarifying|The AI review needs your call"),
    ("Copilot", r"Copilot |GitHub didn't request a Copilot review|copilot failed:"),
    ("CI", r"CI hasn't finished|No checks ran|CI needs|ci failed:"),
    ("setup", r"Set git user|no prompt called|\S+ has gone, and \S+ with it|\S+ is checked out in|The worktree (may|still) hold|Putting the change's files back|The diff you said yes to may be only partly applied|\S+ is blocked at Claude Code's trust prompt|\S+ has changed since the last review|\S+ holds no work, and workshop can't"),
    ("stack", r"The PR for \S+ below it|\S+ has commits of its own on|Moving onto"),
    ("safety", r"\S+ (went against|ended, but) the diff rules|\S+ committed what looks like a secret|\S+ adds or changes hooks|The hooks in|\S+ changed (lockfiles|tracked files)|\S+ left processes running|\S+ is read-only but changed|The agreed glossary and ADRs look like|The clone at .+ has a (tag|local branch) named"),
    ("commit refused", r"origin/\S+ isn't merged into|Merging the PR's head|Couldn't move|The agreed glossary and ADRs weren't written|The ticket's design has a glossary"),
    ("push refused", r"Someone else pushed|The PR's head is|The PR is \S+, so workshop won't push|The worktree is on|The fixes in|GitHub has"),
    ("report", r"\S+ finished without writing|\S+ gave no valid verdict|\S+ left (hidden tests|a report)|\S+ showed nothing:|\S+ has nothing to check|\S+ needs (branch|a title)|The line `OWNS:|PR \d+ and PR \d+ both own|A HANDOFF line|PR \d+'s size wasn't set|The report's glossary|\S+ is missing, so there is nothing to post|You approved proposal|\S+ has no readable|\S+ says .* with no blocking finding|This TOPIC line in|\S+ lists no sub-topics"),
    ("proof", r"The proof's|A hidden test's run|The hidden tests go where|A finding's test run would write"),
    ("step failed", r"\S+ failed\. |The fix after qa failed changed no files|\S+'s fixes failed twice"),
    ("tool error", r"\S+( \S+){0,2} +failed: |GitHub didn't merge |Attaching \S+ to \S+ failed|Publishing to .* failed|The failed checks couldn't be rerun"),
    ("blocked", r"No tests could be written|The app couldn't be run"),
    ("rejected", r"Rejected at "),
    ("your note", r"You stopped it at \S+ with a note|Done line \d+ is saved, but"),
    ("nothing to do", r"The agents changed nothing|\S+ has no new commits|This run works on a PR that exists|\S+ hasn't stopped"),
    ("other", r"The branch couldn't move onto the PR below it\."),
)
# The codes that give a group by themselves, each with the groups its text can still pick. Any other code leaves it to the text.
BY_CODE: dict[str, tuple[str, tuple[str, ...]]] = {
    "budget": ("budget", ()),
    "report": ("report", ()),
    "gate": ("rejected", ()),
    "denied": ("question", ()),
    "rule": ("safety", ()),
    "rounds": ("round cap", ("watch", "step failed")),
    "conflict": ("conflict", ("stack", "commit refused", "other")),
    "question": ("question", ("setup", "blocked", "CI")),
}
RAW_ERROR = r"\S+( \S+){0,2} +failed: "  # `<step> failed: <error>`, whose code is that of the error
# For a stop with no code. Only the codes the figures ask about, each where no other code words a stop that way.
OLD_TEXT = (
    ("budget", BUDGET),
    ("rounds", r"\S+ still says \S+ after \d+ (rounds|tries)\.|\S+ sent \d+ bad diffs for"),
    ("gate", r"Rejected at |\S+ needs your approval\.\Z|The report needs your go: "),
    ("denied", ASKED + rf"(?s:.*)\n\n{REFUSED} before it asked"),
    ("question", ASKED + rf"(?!(?s:.*)\n\n{REFUSED} before it asked)"),
)
NOT_A_CAP = r"watch:|\S+'s fixes failed twice|\S+ still says \S+ after \d+ tries|\S+ sent \d+ bad diffs for"  # `rounds`, but no round cap of a send-back


def kind_of(reason: str, code: object = "") -> str:
    """The group of a stop in the figures."""
    said = next((kind for kind, words in KINDS if re.match(words, reason)), None)
    if not listed(code) or code not in BY_CODE or re.match(RAW_ERROR, reason):
        return said or "other"
    group, finer = BY_CODE[code]
    return said if said in finer else group


def old_code(reason: str) -> str:
    """The code of a stop from before the codes, or `unknown` where its text doesn't settle one."""
    found = [code for code, words in OLD_TEXT if re.match(words, reason)]
    return found[0] if len(found) == 1 else UNKNOWN


def _read(reason: str, code: object) -> str:
    return code if listed(code) and code != UNKNOWN else old_code(reason)


def wait_in_stops(reason: str, code: object) -> bool:
    """Whether a wait is one of the stops in the figures."""
    return _read(reason, code) in ("question", "denied", "budget") and not reason.startswith(CARD)


def wait_in_trial(reason: str, code: object) -> bool:
    """Whether a wait counts as a stop of a trial arm. Waits for the budget or at a gate don't, though a card at a gate does."""
    found = _read(reason, code)
    return found != "budget" and (found != "gate" or reason.startswith(CARD))


def caps(events: list[dict[str, Any]]) -> dict[int, str]:
    """By its place among one run's events, each stop at a round cap and the step that hit it."""
    found: dict[int, str] = {}
    logged: set[str] = set()
    last = ""
    for at, e in enumerate(events):
        if e["type"] == "step":
            last = e["step"]
            logged.add(last)
        elif e["type"] == "parked" and _read(e["reason"], e.get("reason_code")) == "rounds" and not re.match(NOT_A_CAP, e["reason"]):
            first = e["reason"].partition(" ")[0]
            found[at] = first if first in logged or CAPPED.match(e["reason"]) else last
    return found
