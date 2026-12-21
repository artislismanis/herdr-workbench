"""Why a run is held, or why a moving run is kept back, as one short word. The sentence a person reads goes beside it in `detail`."""

from dataclasses import dataclass

FAILURE, PLANNED, TALK, WORKING = "failure", "planned", "talk", "working"
RETRY, ANSWER = "retry", "answer"


@dataclass(frozen=True)
class Reason:
    type: str  # failure stops red, planned and talk stop yellow, and working keeps the run moving
    group: str  # what `workshop stats` counts it under, where "other" for a planned word isn't counted
    lead: str = ""  # what the lead agent may do: retry the step, or answer where an agent's step asks. Nothing where it's empty


REASONS = {
    "asks": Reason(PLANNED, "question", ANSWER),
    "refused": Reason(PLANNED, "question"),
    "budget": Reason(PLANNED, "budget"),
    "gate": Reason(PLANNED, "other", ANSWER),
    "release": Reason(PLANNED, "other", ANSWER),
    "ready": Reason(PLANNED, "other", ANSWER),
    "live": Reason(PLANNED, "other", ANSWER),
    "merge": Reason(PLANNED, "other", ANSWER),
    "queued": Reason(TALK, "other"),
    "talk": Reason(TALK, "other"),
    "limit": Reason(WORKING, "other"),
    "later": Reason(WORKING, "other"),
    "login": Reason(FAILURE, "login"),
    "watch": Reason(FAILURE, "watch"),
    "rounds": Reason(FAILURE, "round cap"),
    "gone": Reason(FAILURE, "agent gone", RETRY),
    "quiet": Reason(FAILURE, "quiet", RETRY),
    "deadline": Reason(FAILURE, "deadline", RETRY),
    "ci": Reason(FAILURE, "CI", RETRY),
    "setup": Reason(FAILURE, "setup", RETRY),
    "checked-out": Reason(FAILURE, "setup"),
    "trust": Reason(FAILURE, "setup"),
    "stack": Reason(FAILURE, "stack", RETRY),
    "stack-gone": Reason(FAILURE, "stack"),
    "stack-conflict": Reason(FAILURE, "stack"),
    "safety": Reason(FAILURE, "safety", RETRY),
    "secret": Reason(FAILURE, "safety"),
    "hooks": Reason(FAILURE, "safety"),
    "tracked": Reason(FAILURE, "safety"),
    "commit": Reason(FAILURE, "commit refused", RETRY),
    "unmerged": Reason(FAILURE, "commit refused"),
    "conflict": Reason(FAILURE, "conflict"),
    "conflict-tool": Reason(FAILURE, "conflict", RETRY),
    "pushed": Reason(FAILURE, "push refused"),
    "push": Reason(FAILURE, "push refused", RETRY),
    "report": Reason(FAILURE, "report", RETRY),
    "proof": Reason(FAILURE, "proof", RETRY),
    "proof-changed": Reason(FAILURE, "proof"),
    "failed": Reason(FAILURE, "step failed", RETRY),
    "failed-changed": Reason(FAILURE, "step failed"),
    "premise": Reason(FAILURE, "step failed"),
    "tool": Reason(FAILURE, "tool error", RETRY),
    "blocked": Reason(FAILURE, "blocked", RETRY),
    "rejected": Reason(FAILURE, "rejected"),
    "nothing": Reason(FAILURE, "nothing to do", RETRY),
    "copilot": Reason(FAILURE, "Copilot"),
    "copilot-tool": Reason(FAILURE, "Copilot", RETRY),
    "died": Reason(FAILURE, "command died", RETRY),
    "died-changed": Reason(FAILURE, "command died"),
    "preflight": Reason(FAILURE, "command died"),
    "prompt": Reason(FAILURE, "question"),
    "unclear": Reason(FAILURE, "question", RETRY),
    "review-call": Reason(FAILURE, "question"),
    "time-limit": Reason(FAILURE, "time limit", RETRY),
    "time-limit-changed": Reason(FAILURE, "time limit"),
    "other": Reason(FAILURE, "other", RETRY),
    "restack": Reason(FAILURE, "other"),
}
GROUPS = tuple(dict.fromkeys(r.group for r in REASONS.values()))
UNSURE = Reason("", "")  # a word no list holds, as a run file the script missed would carry


def of(word: str) -> Reason:
    return REASONS.get(word, UNSURE)


def tool_word(step: str) -> str:
    """The word for a step that raised a tool's error, whose group goes by the step's id."""
    return {"fix-conflict": "conflict-tool", "ci": "ci", "copilot": "copilot-tool"}.get(step, "tool")


def counted(word: str) -> str:
    """The stats group a held event counts under, or "" for one that isn't a stop people count."""
    found = of(word)
    return found.group if found.type == FAILURE or found.type == PLANNED and found.group != "other" else ""
