"""Who said the words workshop saves at a stop, and the one label each reader gives them: features/note.md, "Text the Principal sends on its own". Imports nothing of workshop, so any file can use it."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

PRINCIPAL = "principal"  # the `by` of what the Principal sent by command
LEAD = "lead"  # the `by` of a note it left after a clash of two plans
FROM_PRINCIPAL = "This is from the Principal, an agent. No person said it. It settles no review finding and accepts no risk."


def marked(text: str, by: str) -> str:
    """Words for a file or a comment, which has no field for who sent them."""
    return f"{FROM_PRINCIPAL}\n\n{text}" if by and text else text


def said_by(saved: Mapping[str, Any] | str, person: str) -> str:
    """Who said this: a saved entry with its `by`, or text that `marked` made. `person` is what the reader calls a person, and words with no sender are a person's."""
    principal = FROM_PRINCIPAL in saved if isinstance(saved, str) else saved.get("by") in (PRINCIPAL, LEAD)
    return "the Principal, an agent," if principal else person


def in_files(*paths: Path) -> bool:
    """Whether any of these files holds words of the Principal."""
    return any(path.is_file() and bool(said_by(path.read_text(encoding="utf-8", errors="replace"), "")) for path in paths)
