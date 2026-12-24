"""The one word that says why a run is stopped or held, for code to read: docs/reference/run-files.md, The reason code of a stop."""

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
