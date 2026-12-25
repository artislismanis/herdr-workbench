"""Who said the words workshop saves at a stop, and the one label each reader gives them: features/note.md, "Text the Principal sends on its own". Imports nothing of workshop, so any file can use it."""

from pathlib import Path

PERSON = "person"  # the `by` of what a person sent
PRINCIPAL = "principal"  # the `by` of what the Principal sent by command
LEAD = "lead"  # the `by` of a note it left after a clash of two plans
FROM_PRINCIPAL = "This is from the Principal, an agent. No person said it. It settles no review finding and accepts no risk."


def marked(text: str, by: str) -> str:
    """Words for a file or a comment, which has no field for who sent them."""
    return f"{FROM_PRINCIPAL}\n\n{text}" if by == PRINCIPAL and text else text


def said_by(by: str | None, person: str) -> str:
    """What a reader calls the saved sender, where `person` is its name for a person. Empty with none saved, so the reader words that with no person in it."""
    return person if by == PERSON else "the Principal, an agent," if by in (PRINCIPAL, LEAD) else ""


def in_files(*paths: Path) -> bool:
    """Whether any of these files holds words of the Principal."""
    return any(path.is_file() and FROM_PRINCIPAL in path.read_text(encoding="utf-8", errors="replace") for path in paths)
